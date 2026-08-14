from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

SLA_HOURS = {
    "P1": 4,
    "P2": 8,
    "P3": 24,
    "P4": 72,
}

STATUSES = ["open", "wip", "pending", "resolved", "closed"]


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(16), nullable=False)  # requester | agent
    team = db.Column(db.String(64), nullable=True)   # e.g. Platform, Network, App Support
    display_name = db.Column(db.String(120), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "team": self.team,
            "display_name": self.display_name,
        }


class Ticket(db.Model):
    __tablename__ = "tickets"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(4), nullable=False, default="P3")
    status = db.Column(db.String(16), nullable=False, default="open")
    team = db.Column(db.String(64), nullable=False)

    requester_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    sla_due_at = db.Column(db.DateTime, nullable=False)

    # last time the requester viewed this ticket - used to flag unread updates
    requester_last_seen = db.Column(db.DateTime, default=datetime.utcnow)

    requester = db.relationship("User", foreign_keys=[requester_id])
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    updates = db.relationship("TicketUpdate", backref="ticket", order_by="TicketUpdate.created_at", cascade="all, delete-orphan")

    def compute_sla_due(self):
        hours = SLA_HOURS.get(self.priority, 24)
        return datetime.utcnow() + timedelta(hours=hours)

    def is_breached(self):
        return self.status not in ("resolved", "closed") and datetime.utcnow() > self.sla_due_at

    def has_unseen_update(self):
        if not self.updates:
            return False
        last_update = self.updates[-1]
        return last_update.created_at > self.requester_last_seen and last_update.author_id != self.requester_id

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority,
            "status": self.status,
            "team": self.team,
            "requester": self.requester.to_dict() if self.requester else None,
            "assigned_to": self.assigned_to.to_dict() if self.assigned_to else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "sla_due_at": self.sla_due_at.isoformat(),
            "is_breached": self.is_breached(),
            "has_unseen_update": self.has_unseen_update(),
        }


class Attachment(db.Model):
    __tablename__ = "attachments"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    kind = db.Column(db.String(10), nullable=False)  # image | link

    # image fields
    filename = db.Column(db.String(255), nullable=True)
    content_type = db.Column(db.String(100), nullable=True)
    data = db.Column(db.LargeBinary, nullable=True)

    # link field
    url = db.Column(db.String(2048), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    author = db.relationship("User")
    ticket = db.relationship("Ticket", backref=db.backref("attachments", order_by="Attachment.created_at", cascade="all, delete-orphan"))

    def to_dict(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "filename": self.filename,
            "content_type": self.content_type,
            "url": self.url,
            "author": self.author.to_dict() if self.author else None,
            "created_at": self.created_at.isoformat(),
        }


class TicketUpdate(db.Model):
    __tablename__ = "ticket_updates"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    kind = db.Column(db.String(20), nullable=False)  # comment | status_change | assignment
    old_status = db.Column(db.String(16), nullable=True)
    new_status = db.Column(db.String(16), nullable=True)
    note = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    author = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "author": self.author.to_dict() if self.author else None,
            "kind": self.kind,
            "old_status": self.old_status,
            "new_status": self.new_status,
            "note": self.note,
            "created_at": self.created_at.isoformat(),
        }
