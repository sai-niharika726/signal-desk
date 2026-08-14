import os
import requests
from flask import Flask, render_template, request, redirect, url_for, session, flash, Response

app = Flask(__name__)
app.secret_key = os.environ.get("FRONTEND_SECRET_KEY", "dev-secret-change-me")

BACKEND_URL = os.environ.get("BACKEND_URL", "http://backend:5000")

PRIORITIES = ["P1", "P2", "P3", "P4"]
STATUSES = ["open", "wip", "pending", "resolved", "closed"]


def api(method, path, **kwargs):
    resp = requests.request(method, f"{BACKEND_URL}{path}", timeout=10, **kwargs)
    return resp


def current_user():
    return session.get("user")


@app.route("/healthz")
def healthz():
    return {"status": "ok"}


@app.route("/", methods=["GET"])
def root():
    if current_user():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        resp = api("POST", "/api/auth/login", json={"username": username, "password": password})
        if resp.status_code == 200:
            session["user"] = resp.json()["user"]
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
def dashboard():
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    if user["role"] == "requester":
        resp = api("GET", "/api/tickets", params={"requester_id": user["id"]})
        tickets = resp.json()["tickets"]
        return render_template("dashboard_requester.html", user=user, tickets=tickets)
    else:
        status_filter = request.args.get("status", "")
        params = {"team": user["team"]}
        if status_filter:
            params["status"] = status_filter
        resp = api("GET", "/api/tickets", params=params)
        tickets = resp.json()["tickets"]
        return render_template(
            "dashboard_agent.html", user=user, tickets=tickets,
            status_filter=status_filter, statuses=STATUSES
        )


@app.route("/tickets/new", methods=["GET", "POST"])
def new_ticket():
    user = current_user()
    if not user or user["role"] != "requester":
        return redirect(url_for("dashboard"))

    teams = api("GET", "/api/teams").json()["teams"]

    if request.method == "POST":
        payload = {
            "title": request.form.get("title"),
            "description": request.form.get("description"),
            "priority": request.form.get("priority"),
            "team": request.form.get("team"),
            "requester_id": user["id"],
        }
        resp = api("POST", "/api/tickets", json=payload)
        if resp.status_code == 201:
            return redirect(url_for("dashboard"))
        flash("Could not create ticket. Please check the fields.")

    return render_template("new_ticket.html", user=user, teams=teams, priorities=PRIORITIES)


@app.route("/tickets/<int:ticket_id>", methods=["GET"])
def ticket_detail(ticket_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    resp = api("GET", f"/api/tickets/{ticket_id}")
    if resp.status_code != 200:
        flash("Ticket not found.")
        return redirect(url_for("dashboard"))
    ticket = resp.json()["ticket"]

    # requester viewing clears their "unseen update" flag
    if user["role"] == "requester" and ticket["requester"]["id"] == user["id"]:
        api("PATCH", f"/api/tickets/{ticket_id}/seen")

    agents = []
    if user["role"] == "agent":
        agents = api("GET", "/api/agents", params={"team": ticket["team"]}).json()["agents"]

    return render_template(
        "ticket_detail.html", user=user, ticket=ticket,
        statuses=STATUSES, agents=agents
    )


@app.route("/tickets/<int:ticket_id>/status", methods=["POST"])
def change_status(ticket_id):
    user = current_user()
    if not user or user["role"] != "agent":
        return redirect(url_for("dashboard"))

    payload = {
        "status": request.form.get("status"),
        "note": request.form.get("note"),
        "author_id": user["id"],
    }
    resp = api("PATCH", f"/api/tickets/{ticket_id}/status", json=payload)
    if resp.status_code != 200:
        flash(resp.json().get("error", "Could not update status."))
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.route("/tickets/<int:ticket_id>/assign", methods=["POST"])
def assign(ticket_id):
    user = current_user()
    if not user or user["role"] != "agent":
        return redirect(url_for("dashboard"))

    payload = {"agent_id": request.form.get("agent_id"), "author_id": user["id"]}
    api("PATCH", f"/api/tickets/{ticket_id}/assign", json=payload)
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.route("/tickets/<int:ticket_id>/attachments/image", methods=["POST"])
def upload_image(ticket_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    file = request.files.get("file")
    if not file or file.filename == "":
        flash("Choose a file first.")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))

    resp = api(
        "POST", f"/api/tickets/{ticket_id}/attachments/image",
        files={"file": (file.filename, file.stream, file.content_type)},
        data={"author_id": user["id"]},
    )
    if resp.status_code != 201:
        flash(resp.json().get("error", "Could not upload file."))
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.route("/tickets/<int:ticket_id>/attachments/link", methods=["POST"])
def add_link(ticket_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    url_value = request.form.get("url", "").strip()
    payload = {"url": url_value, "author_id": user["id"]}
    resp = api("POST", f"/api/tickets/{ticket_id}/attachments/link", json=payload)
    if resp.status_code != 201:
        flash(resp.json().get("error", "Could not add link."))
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.route("/attachments/<int:attachment_id>/raw")
def raw_attachment(attachment_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    resp = api("GET", f"/api/attachments/{attachment_id}/raw")
    if resp.status_code != 200:
        return "Not found", 404
    return Response(resp.content, mimetype=resp.headers.get("Content-Type"))


@app.route("/tickets/<int:ticket_id>/comment", methods=["POST"])
def comment(ticket_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    payload = {"note": request.form.get("note"), "author_id": user["id"]}
    api("POST", f"/api/tickets/{ticket_id}/comments", json=payload)
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)
