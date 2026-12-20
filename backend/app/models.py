from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("supplier_key", "sku", "is_alternative", name="uq_cart_supplier_sku_alt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_no: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_item_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_alternative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_new_item: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    group_id: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)

    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    supplier_raw: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    supplier_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    supplier_display: Mapped[str] = mapped_column(String(256), nullable=False)
    cat: Mapped[str] = mapped_column(String(64), nullable=False, default="—")

    unit_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    in_stock: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    average_sales: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    monthly_sales_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    outlier_indices_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    margin: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    last_purchased: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    last_sold: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    ordered_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    calculated_recommended_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    double_order_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_special_order: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class OrderTicket(Base):
    __tablename__ = "order_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    po_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    supplier_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    supplier_display: Mapped[str] = mapped_column(String(256), nullable=False)

    # pending_po | po_created | quote_received | dispatched | booked_in | cancelled
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_po", index=True)
    # standard | action_required
    ticket_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="standard", index=True)

    parent_ticket_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="SET NULL"), nullable=True
    )
    action_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    resolved_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list["OrderTicketItem"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="OrderTicketItem.id"
    )
    documents: Mapped[list["TicketDocument"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketDocument.uploaded_at.desc()"
    )
    events: Mapped[list["TicketEvent"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketEvent.created_at.desc()"
    )
    document_lines: Mapped[list["TicketDocumentLine"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketDocumentLine.id"
    )
    discrepancies: Mapped[list["TicketDiscrepancy"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketDiscrepancy.id"
    )


class OrderTicketItem(Base):
    __tablename__ = "order_ticket_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )

    item_no: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_item_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_alternative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_new_item: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    group_id: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)

    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    supplier_raw: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    cat: Mapped[str] = mapped_column(String(64), nullable=False, default="—")

    unit_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    in_stock: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    average_sales: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    monthly_sales_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    outlier_indices_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    margin: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    last_purchased: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    last_sold: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    image_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    original_ordered_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    current_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    quoted_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sales_order_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    received_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quoted_unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sales_order_unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    qty_lowered_by_quote: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    calculated_recommended_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    double_order_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_special_order: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    shortfall_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    shortfall_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    ticket: Mapped["OrderTicket"] = relationship(back_populates="items")


class TicketDocument(Base):
    __tablename__ = "ticket_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # po | quote | sales_order | grv
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_revision: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    label: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    reconciliation_mode: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    ticket: Mapped["OrderTicket"] = relationship(back_populates="documents")


class TicketEvent(Base):
    __tablename__ = "ticket_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    to_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    actor_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    ticket: Mapped["OrderTicket"] = relationship(back_populates="events")


class TicketDocumentLine(Base):
    __tablename__ = "ticket_document_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ticket_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ticket_item_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("order_ticket_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_sku: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    line_total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_unexpected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    match_method: Mapped[str] = mapped_column(String(32), nullable=False, default="exact")
    parse_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    ticket: Mapped["OrderTicket"] = relationship(back_populates="document_lines")


class TicketDiscrepancy(Base):
    __tablename__ = "ticket_discrepancies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("order_tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ticket_item_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("order_ticket_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("ticket_documents.id", ondelete="SET NULL"), nullable=True
    )
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # qty_shortfall | qty_overage | price_increase | price_decrease | missing_item | unexpected_item
    discrepancy_type: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_sku: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actual_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expected_unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_diff: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_diff_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    acknowledged_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    ticket: Mapped["OrderTicket"] = relationship(back_populates="discrepancies")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    sessions: Mapped[list["AuthSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="sessions")


class SupplierSetting(Base):
    __tablename__ = "supplier_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    supplier_display: Mapped[str] = mapped_column(String(256), nullable=False)
    free_delivery_min: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class FeedbackSubmission(Base):
    __tablename__ = "feedback_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # bug | feature
    feedback_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    steps_to_reproduce: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    reporter_username: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    reporter_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    context_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    github_forwarded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    github_issue_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    github_issue_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    github_error: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
