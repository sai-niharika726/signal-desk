import os
from datetime import datetime
from flask import Flask, request, jsonify, Response
from models import db, User, Ticket, TicketUpdate, Attachment, STATUSES, SLA_HOURS

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8MB upload cap

DB_USER = os.environ.get("POSTGRES_USER", "signal")
DB_PASS = os.environ.get("POSTGRES_PASSWORD", "signal")
DB_HOST = os.environ.get("POSTGRES_HOST", "db")
DB_PORT = os.environ.get("POSTGRES_PORT", "5432")
DB_NAME = os.environ.get("POSTGRES_DB", "signaldesk")

app.config["SQLALCHEMY_DATABASE_URI"] = (
    f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)


def seed_if_empty():
    if User.query.count() > 0:
        return
    demo_users = [
        {"username": "priya", "password": "priya123", "role": "requester", "team": None, "display_name": "Priya Nair"},
        {"username": "arjun", "password": "arjun123", "role": "requester", "team": None, "display_name": "Arjun Rao"},
        {"username": "rakesh", "password": "rakesh123", "role": "agent", "team": "Platform", "display_name": "Rakesh K (Platform)"},
        {"username": "sneha", "password": "sneha123", "role": "agent", "team": "Network", "display_name": "Sneha M (Network)"},
    ]
    for u in demo_users:
        user = User(username=u["username"], role=u["role"], team=u["team"], display_name=u["display_name"])
        user.set_password(u["password"])
        db.session.add(user)
    db.session.commit()


@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json(force=True)
    username = data.get("username", "")
    password = data.get("password", "")
    user = User.query.filter_by(username=username).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "invalid credentials"}), 401
    return jsonify({"user": user.to_dict()})


@app.route("/api/teams")
def teams():
    rows = db.session.query(User.team).filter(User.role == "agent").distinct().all()
    return jsonify({"teams": [r[0] for r in rows if r[0]]})


@app.route("/api/tickets", methods=["GET"])
def list_tickets():
    """
    Query params:
      requester_id=<id>          -> tickets raised by this user
      team=<team> & role=agent   -> queue view for a support team
      status=<status>            -> optional filter
    """
    q = Ticket.query

    requester_id = request.args.get("requester_id")
    team = request.args.get("team")
    status = request.args.get("status")

    if requester_id:
        q = q.filter(Ticket.requester_id == int(requester_id))
    if team:
        q = q.filter(Ticket.team == team)
    if status:
        q = q.filter(Ticket.status == status)

    tickets = q.order_by(Ticket.created_at.desc()).all()
    return jsonify({"tickets": [t.to_dict() for t in tickets]})


@app.route("/api/tickets", methods=["POST"])
def create_ticket():
    data = request.get_json(force=True)
    required = ["title", "description", "priority", "team", "requester_id"]
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({"error": f"missing fields: {missing}"}), 400

    ticket = Ticket(
        title=data["title"],
        description=data["description"],
        priority=data["priority"],
        team=data["team"],
        requester_id=int(data["requester_id"]),
        status="open",
    )
    ticket.sla_due_at = ticket.compute_sla_due()
    db.session.add(ticket)
    db.session.flush()

    update = TicketUpdate(
        ticket_id=ticket.id,
        author_id=ticket.requester_id,
        kind="status_change",
        old_status=None,
        new_status="open",
        note="Ticket raised.",
    )
    db.session.add(update)
    db.session.commit()
    return jsonify({"ticket": ticket.to_dict()}), 201


@app.route("/api/tickets/<int:ticket_id>", methods=["GET"])
def get_ticket(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    payload = ticket.to_dict()
    payload["updates"] = [u.to_dict() for u in ticket.updates]
    payload["attachments"] = [a.to_dict() for a in ticket.attachments]
    return jsonify({"ticket": payload})


@app.route("/api/tickets/<int:ticket_id>/status", methods=["PATCH"])
def update_status(ticket_id):
    """Agent transitions ticket status. A note is required so the requester
    always gets a visible reason for the change (esp. when moved to pending)."""
    ticket = Ticket.query.get_or_404(ticket_id)
    data = request.get_json(force=True)

    new_status = data.get("status")
    note = data.get("note", "").strip()
    author_id = data.get("author_id")

    if new_status not in STATUSES:
        return jsonify({"error": f"invalid status, must be one of {STATUSES}"}), 400
    if not note:
        return jsonify({"error": "a note is required when changing status"}), 400
    if not author_id:
        return jsonify({"error": "author_id required"}), 400

    old_status = ticket.status
    ticket.status = new_status
    ticket.updated_at = datetime.utcnow()

    update = TicketUpdate(
        ticket_id=ticket.id,
        author_id=int(author_id),
        kind="status_change",
        old_status=old_status,
        new_status=new_status,
        note=note,
    )
    db.session.add(update)
    db.session.commit()
    return jsonify({"ticket": ticket.to_dict()})


@app.route("/api/tickets/<int:ticket_id>/assign", methods=["PATCH"])
def assign_ticket(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    data = request.get_json(force=True)
    agent_id = data.get("agent_id")
    author_id = data.get("author_id")

    agent = User.query.get_or_404(agent_id)
    ticket.assigned_to_id = agent.id
    ticket.updated_at = datetime.utcnow()

    update = TicketUpdate(
        ticket_id=ticket.id,
        author_id=int(author_id) if author_id else agent.id,
        kind="assignment",
        note=f"Assigned to {agent.display_name}.",
    )
    db.session.add(update)
    db.session.commit()
    return jsonify({"ticket": ticket.to_dict()})


@app.route("/api/tickets/<int:ticket_id>/comments", methods=["POST"])
def add_comment(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    data = request.get_json(force=True)
    note = data.get("note", "").strip()
    author_id = data.get("author_id")

    if not note:
        return jsonify({"error": "note is required"}), 400

    update = TicketUpdate(
        ticket_id=ticket.id,
        author_id=int(author_id),
        kind="comment",
        note=note,
    )
    ticket.updated_at = datetime.utcnow()
    db.session.add(update)
    db.session.commit()
    return jsonify({"ticket": ticket.to_dict()})


@app.route("/api/tickets/<int:ticket_id>/seen", methods=["PATCH"])
def mark_seen(ticket_id):
    """Requester opened the ticket - clears the 'unseen update' flag."""
    ticket = Ticket.query.get_or_404(ticket_id)
    ticket.requester_last_seen = datetime.utcnow()
    db.session.commit()
    return jsonify({"ticket": ticket.to_dict()})


@app.route("/api/tickets/<int:ticket_id>/attachments/image", methods=["POST"])
def upload_image(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)

    if "file" not in request.files:
        return jsonify({"error": "no file provided"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "empty filename"}), 400

    allowed = {"image/png", "image/jpeg", "image/gif", "image/webp"}
    if file.content_type not in allowed:
        return jsonify({"error": f"unsupported content type: {file.content_type}"}), 400

    author_id = request.form.get("author_id")
    if not author_id:
        return jsonify({"error": "author_id required"}), 400

    attachment = Attachment(
        ticket_id=ticket.id,
        author_id=int(author_id),
        kind="image",
        filename=file.filename,
        content_type=file.content_type,
        data=file.read(),
    )
    db.session.add(attachment)
    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({"attachment": attachment.to_dict()}), 201


@app.route("/api/tickets/<int:ticket_id>/attachments/link", methods=["POST"])
def add_link(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    data = request.get_json(force=True)
    url = data.get("url", "").strip()
    author_id = data.get("author_id")

    if not url:
        return jsonify({"error": "url is required"}), 400
    if not (url.startswith("http://") or url.startswith("https://")):
        return jsonify({"error": "url must start with http:// or https://"}), 400
    if not author_id:
        return jsonify({"error": "author_id required"}), 400

    attachment = Attachment(
        ticket_id=ticket.id,
        author_id=int(author_id),
        kind="link",
        url=url,
    )
    db.session.add(attachment)
    ticket.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({"attachment": attachment.to_dict()}), 201


@app.route("/api/attachments/<int:attachment_id>/raw", methods=["GET"])
def raw_attachment(attachment_id):
    attachment = Attachment.query.get_or_404(attachment_id)
    if attachment.kind != "image" or not attachment.data:
        return jsonify({"error": "not an image attachment"}), 404
    return Response(attachment.data, mimetype=attachment.content_type)


@app.route("/api/agents", methods=["GET"])
def list_agents():
    team = request.args.get("team")
    q = User.query.filter_by(role="agent")
    if team:
        q = q.filter_by(team=team)
    return jsonify({"agents": [a.to_dict() for a in q.all()]})


with app.app_context():
    db.create_all()
    seed_if_empty()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
