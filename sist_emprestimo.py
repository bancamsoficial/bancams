"""CrediFlow: API multiempresa para PostgreSQL e Railway."""

from __future__ import annotations

import os
import secrets
import time
import uuid
from calendar import monthrange
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, create_engine, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

ROOT = Path(__file__).parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip() or "sqlite:///./crediflow.db"
IS_RAILWAY_DEPLOYMENT = bool(os.getenv("RAILWAY_ENVIRONMENT"))
SESSION_SECRET = os.getenv("SESSION_SECRET")
SESSION_IDLE_TIMEOUT_SECONDS = 180
TRIAL_DAYS = 8
MODULE_PERMISSIONS = {
    "dashboard",
    "clients",
    "loans",
    "payments",
    "simulator",
    "reports",
    "ranking",
    "settings",
}
if IS_RAILWAY_DEPLOYMENT and not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET deve ser configurada no Railway.")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
password_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    registration_document: Mapped[str | None] = mapped_column(String(14), unique=True, nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    plan_type: Mapped[str] = mapped_column(String(20), default="none", nullable=False)
    plan_started_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    plan_expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    users: Mapped[list[User]] = relationship(back_populates="company", cascade="all, delete-orphan")
    clients: Mapped[list[Client]] = relationship(back_populates="company", cascade="all, delete-orphan")
    loans: Mapped[list[Loan]] = relationship(back_populates="company", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="admin")
    permissions: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    company: Mapped[Company | None] = relationship(back_populates="users")


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    cpf: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(9), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    company: Mapped[Company] = relationship(back_populates="clients")
    loans: Mapped[list[Loan]] = relationship(back_populates="client", cascade="all, delete-orphan")


class Loan(Base):
    __tablename__ = "loans"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="RESTRICT"), index=True)
    contract_number: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    principal: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    installments_total: Mapped[int] = mapped_column(Integer)
    installments_paid: Mapped[int] = mapped_column(Integer, default=0)
    formula_version: Mapped[int] = mapped_column(Integer, default=2)
    first_due_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    company: Mapped[Company] = relationship(back_populates="loans")
    client: Mapped[Client] = relationship(back_populates="loans")
    payments: Mapped[list[Payment]] = relationship(back_populates="loan", cascade="all, delete-orphan")


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    loan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loans.id", ondelete="RESTRICT"), index=True)
    paid_on: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    late_charge: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    method: Mapped[str] = mapped_column(String(30))
    installments_applied: Mapped[int] = mapped_column(Integer, default=0)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    loan: Mapped[Loan] = relationship(back_populates="payments")


class CompanySettings(Base):
    __tablename__ = "company_settings"
    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=20)
    late_fee_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=2)
    daily_late_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=0.033)
    company: Mapped[Company] = relationship()


class CapitalContribution(Base):
    __tablename__ = "capital_contributions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_on: Mapped[date] = mapped_column(Date, default=date.today)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_name: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80))
    module: Mapped[str] = mapped_column(String(80))
    details: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class LoginInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class CompanyInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    admin_name: str = Field(min_length=2, max_length=120)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=128)


class CompanySubscriptionInput(BaseModel):
    plan_type: Literal["users_5", "users_10", "users_unlimited"]
    starts_on: date


class RegistrationInput(BaseModel):
    registration_document: str = Field(min_length=11, max_length=18)
    company_name: str = Field(min_length=2, max_length=120)
    admin_name: str = Field(min_length=2, max_length=120)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=128)


class ClientInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    cpf: str = Field(min_length=11, max_length=20)
    phone: str = Field(min_length=8, max_length=30)
    postal_code: str | None = Field(default=None, max_length=9)
    address: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)


class ClientUpdateInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    cpf: str = Field(min_length=11, max_length=20)
    phone: str = Field(min_length=8, max_length=30)
    postal_code: str | None = Field(default=None, max_length=9)
    address: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)


class CompanyUserInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    permissions: list[str] = Field(default_factory=list)


class CompanyUserUpdateInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    permissions: list[str] = Field(default_factory=list)


class PasswordResetInput(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class LoanInput(BaseModel):
    client_id: uuid.UUID
    principal: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    interest_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)
    installments_total: int = Field(ge=1, le=60)
    first_due_date: date


class LoanUpdateInput(BaseModel):
    principal: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    interest_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)
    installments_total: int = Field(ge=1, le=60)
    first_due_date: date


class CapitalContributionInput(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    description: str | None = Field(default=None, max_length=255)
    occurred_on: date


class PaymentInput(BaseModel):
    loan_id: uuid.UUID
    paid_on: date
    value: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    late_charge: Decimal = Field(default=0, ge=0, max_digits=12, decimal_places=2)
    discount: Decimal = Field(default=0, ge=0, max_digits=12, decimal_places=2)
    method: Literal["Pix", "Transferência", "Dinheiro", "Boleto"]


class PaymentReversalInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class SettingsInput(BaseModel):
    interest_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)
    late_fee_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)
    daily_late_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)


def get_db():
    with SessionLocal() as db:
        yield db


def public_user(user: User) -> dict:
    company = None if user.company is None else {"id": str(user.company.id), "name": user.company.name, "isActive": user.company.is_active}
    permissions = sorted(MODULE_PERMISSIONS) if user.role in {"admin", "superadmin"} else [item for item in user.permissions.split(",") if item]
    return {"id": str(user.id), "name": user.name, "email": user.email, "role": user.role, "permissions": permissions, "company": company}


def authenticated_user(user: User, request: Request) -> dict:
    return {**public_user(user), "csrfToken": request.session["csrf_token"]}


def start_session(request: Request, user: User) -> None:
    request.session.clear()
    request.session["user_id"] = str(user.id)
    request.session["last_activity"] = time.time()
    request.session["csrf_token"] = secrets.token_urlsafe(32)


def validate_csrf(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    expected_token = request.session.get("csrf_token")
    provided_token = request.headers.get("x-csrf-token")
    if not expected_token or not provided_token or not secrets.compare_digest(expected_token, provided_token):
        raise HTTPException(status_code=403, detail="Token de segurança inválido. Atualize a página e tente novamente.")


def audit(db: Session, request: Request, user: User | None, action: str, module: str, details: str | None = None) -> None:
    forwarded = request.headers.get("x-forwarded-for", "")
    ip_address = forwarded.split(",")[0].strip() or (request.client.host if request.client else None)
    db.add(AuditLog(
        company_id=user.company_id if user else None,
        user_id=user.id if user else None,
        user_name=user.name if user else "Anônimo",
        action=action,
        module=module,
        details=details,
        ip_address=ip_address,
        device=request.headers.get("user-agent"),
    ))


def valid_permissions(permissions: list[str]) -> str:
    invalid = set(permissions) - MODULE_PERMISSIONS
    if invalid:
        raise HTTPException(status_code=422, detail="Permissões informadas são inválidas.")
    return ",".join(sorted(set(permissions)))


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Autenticação necessária.")
    validate_csrf(request)
    last_activity = request.session.get("last_activity", 0)
    if time.time() - last_activity >= SESSION_IDLE_TIMEOUT_SECONDS:
        try:
            expired_user = db.get(User, uuid.UUID(user_id))
        except ValueError:
            expired_user = None
        if expired_user:
            audit(db, request, expired_user, "Logout por inatividade", "Autenticação")
            db.commit()
        request.session.clear()
        raise HTTPException(status_code=401, detail="Sua sessão expirou por inatividade.")
    user = db.get(User, uuid.UUID(user_id))
    if not user or not user.is_active:
        request.session.clear()
        raise HTTPException(status_code=401, detail="Sessão inválida.")
    if user.role != "superadmin" and (not user.company or not company_access_allowed(user.company)):
        raise HTTPException(status_code=403, detail="Empresa bloqueada. Contate o administrador da plataforma.")
    request.session["last_activity"] = time.time()
    return user


def company_user(user: User = Depends(current_user)) -> User:
    if user.role == "superadmin" or user.company_id is None:
        raise HTTPException(status_code=403, detail="Acesso operacional requer uma empresa.")
    return user


def company_admin(user: User = Depends(company_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Acesso restrito ao administrador da empresa.")
    return user


def require_permission(user: User, permission: str) -> None:
    if user.role == "admin" or permission in user.permissions.split(","):
        return
    raise HTTPException(status_code=403, detail="Seu usuário não possui permissão para este módulo.")


def has_permission(user: User, permission: str) -> bool:
    return user.role == "admin" or permission in user.permissions.split(",")


def superadmin(user: User = Depends(current_user)) -> User:
    if user.role != "superadmin":
        raise HTTPException(status_code=403, detail="Acesso restrito ao superadmin.")
    return user


def loan_total(loan: Loan) -> Decimal:
    interest_multiplier = loan.installments_total if loan.formula_version == 1 else 1
    return (loan.principal * (Decimal("1") + (loan.interest_rate / 100) * interest_multiplier)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def installment_value(loan: Loan) -> Decimal:
    return (loan_total(loan) / loan.installments_total).quantize(Decimal("0.01"), ROUND_HALF_UP)


def installment_due(loan: Loan, installment_index: int) -> Decimal:
    if installment_index < loan.installments_total - 1:
        return installment_value(loan)
    return loan_total(loan) - installment_value(loan) * (loan.installments_total - 1)


def outstanding_balance(loan: Loan) -> Decimal:
    return sum(
        (installment_due(loan, index) for index in range(loan.installments_paid, loan.installments_total)),
        Decimal("0"),
    )


def installment_due_date(loan: Loan, installment_index: int) -> date:
    month = loan.first_due_date.month - 1 + installment_index
    year = loan.first_due_date.year + month // 12
    due_month = month % 12 + 1
    return date(year, due_month, min(loan.first_due_date.day, monthrange(year, due_month)[1]))


def next_due_date(loan: Loan) -> date:
    return installment_due_date(loan, loan.installments_paid)


def late_charge_due(loan: Loan, installment_index: int, paid_on: date, settings: CompanySettings) -> Decimal:
    overdue_days = max((paid_on - installment_due_date(loan, installment_index)).days, 0)
    if not overdue_days:
        return Decimal("0.00")
    installment = installment_due(loan, installment_index)
    rate = settings.late_fee_rate + settings.daily_late_rate * overdue_days
    return (installment * rate / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def payment_quote(loan: Loan, paid_on: date, settings: CompanySettings) -> dict:
    if loan.installments_paid >= loan.installments_total:
        raise HTTPException(status_code=409, detail="Este contrato já está quitado.")
    installment = installment_due(loan, loan.installments_paid)
    late_charge = late_charge_due(loan, loan.installments_paid, paid_on, settings)
    return {
        "installmentValue": float(installment),
        "lateCharge": float(late_charge),
        "totalDue": float(installment + late_charge),
        "dueDate": next_due_date(loan).isoformat(),
    }


def loan_status(loan: Loan) -> str:
    if loan.installments_paid >= loan.installments_total:
        return "Pago"
    return "Atrasado" if next_due_date(loan) < date.today() else "Em aberto"


def serialize_loan(loan: Loan) -> dict:
    next_installment = Decimal("0") if loan.installments_paid >= loan.installments_total else installment_due(loan, loan.installments_paid)
    return {"id": str(loan.id), "contractNumber": loan.contract_number, "clientId": str(loan.client_id), "client": loan.client.name, "principal": float(loan.principal), "interestRate": float(loan.interest_rate), "total": float(loan_total(loan)), "installmentsTotal": loan.installments_total, "installmentsPaid": loan.installments_paid, "installmentValue": float(installment_value(loan)), "nextInstallmentValue": float(next_installment), "outstandingBalance": float(outstanding_balance(loan)), "firstDueDate": loan.first_due_date.isoformat(), "nextDueDate": next_due_date(loan).isoformat(), "createdAt": loan.created_at.date().isoformat(), "status": loan_status(loan)}


def contract_document(loan: Loan) -> dict:
    client = loan.client
    return {
        "company": loan.company.name,
        "contractNumber": loan.contract_number,
        "issuedOn": loan.created_at.date().isoformat(),
        "client": {
            "name": client.name,
            "cpf": client.cpf,
            "phone": client.phone,
            "address": client.address or "Não informado",
            "postalCode": client.postal_code or "Não informado",
        },
        "principal": float(loan.principal),
        "interestRate": float(loan.interest_rate),
        "total": float(loan_total(loan)),
        "installmentsTotal": loan.installments_total,
        "installments": [
            {
                "number": installment_index + 1,
                "dueDate": installment_due_date(loan, installment_index).isoformat(),
                "value": float(installment_due(loan, installment_index)),
            }
            for installment_index in range(loan.installments_total)
        ],
    }


def payment_receipt_document(payment: Payment) -> dict:
    loan = payment.loan
    return {
        "receiptNumber": str(payment.id).split("-")[0].upper(),
        "company": loan.company.name,
        "paidOn": payment.paid_on.isoformat(),
        "client": {"name": loan.client.name, "cpf": loan.client.cpf},
        "contractNumber": loan.contract_number,
        "value": float(payment.value),
        "lateCharge": float(payment.late_charge),
        "discount": float(payment.discount),
        "method": payment.method,
        "installmentsApplied": payment.installments_applied,
        "status": "Revertido" if payment.reversed_at else "Pago",
    }


def company_settings(company_id: uuid.UUID, db: Session) -> CompanySettings:
    settings = db.get(CompanySettings, company_id)
    if settings:
        return settings
    settings = CompanySettings(company_id=company_id)
    db.add(settings)
    db.flush()
    return settings


def finance_summary(company_id: uuid.UUID, db: Session) -> dict:
    contributions = db.scalars(select(CapitalContribution).where(CapitalContribution.company_id == company_id).order_by(CapitalContribution.occurred_on.desc(), CapitalContribution.created_at.desc())).all()
    loans = db.scalars(select(Loan).where(Loan.company_id == company_id)).all()
    payments = db.scalars(select(Payment).where(Payment.company_id == company_id, Payment.reversed_at.is_(None))).all()
    capital = sum((item.amount for item in contributions), Decimal("0"))
    disbursed = sum((loan.principal for loan in loans), Decimal("0"))
    received = sum((payment.value for payment in payments), Decimal("0"))
    receivable = sum((outstanding_balance(loan) for loan in loans), Decimal("0"))
    recovered_principal = sum((loan.principal * Decimal(loan.installments_paid) / loan.installments_total for loan in loans), Decimal("0"))
    return {
        "capital": float(capital),
        "availableCapital": float(capital - disbursed + received),
        "accountsPayable": float(disbursed),
        "accountsReceivable": float(receivable),
        "received": float(received),
        "profit": float(received - recovered_principal),
        "contributions": [{"id": str(item.id), "amount": float(item.amount), "description": item.description, "occurredOn": item.occurred_on.isoformat()} for item in contributions],
    }


def bootstrap_superadmin() -> None:
    email, password = os.getenv("SUPERADMIN_EMAIL"), os.getenv("SUPERADMIN_PASSWORD")
    if not email or not password:
        return
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email.lower())):
            return
        db.add(User(name=os.getenv("SUPERADMIN_NAME", "Superadmin"), email=email.lower(), password_hash=password_context.hash(password), role="superadmin"))
        db.commit()


def rotate_superadmin_password() -> None:
    password = os.getenv("SUPERADMIN_RESET_PASSWORD")
    email = os.getenv("SUPERADMIN_EMAIL")
    if not password:
        return
    if not email:
        raise RuntimeError("SUPERADMIN_EMAIL deve ser configurado para redefinir a senha do superadmin.")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email.lower(), User.role == "superadmin"))
        if not user:
            raise RuntimeError("Superadmin configurado não foi encontrado para redefinição de senha.")
        user.password_hash = password_context.hash(password)
        db.commit()


def normalize_registration_document(value: str) -> str:
    document = "".join(character for character in value if character.isdigit())
    if len(document) not in {11, 14} or len(set(document)) == 1:
        raise HTTPException(status_code=422, detail="Informe um CPF ou CNPJ válido.")
    if len(document) == 11:
        totals = [sum(int(digit) * weight for digit, weight in zip(document[:9], range(10, 1, -1))), sum(int(digit) * weight for digit, weight in zip(document[:10], range(11, 1, -1)))]
        checks = "".join(str(0 if total % 11 < 2 else 11 - total % 11) for total in totals)
        if document[-2:] != checks:
            raise HTTPException(status_code=422, detail="Informe um CPF válido.")
    else:
        def cnpj_digit(digits: str) -> str:
            weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] if len(digits) == 12 else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            total = sum(int(digit) * weight for digit, weight in zip(digits, weights))
            return str(0 if total % 11 < 2 else 11 - total % 11)
        if document[-2:] != cnpj_digit(document[:12]) + cnpj_digit(document[:13]):
            raise HTTPException(status_code=422, detail="Informe um CNPJ válido.")
    return document


def normalize_postal_code(value: str | None) -> str | None:
    if not value:
        return None
    postal_code = "".join(character for character in value if character.isdigit())
    if len(postal_code) != 8:
        raise HTTPException(status_code=422, detail="Informe um CEP válido com 8 dígitos.")
    return f"{postal_code[:5]}-{postal_code[5:]}"


PLAN_MONTHS = {"users_5": 1, "users_10": 1, "users_unlimited": 1}
PLAN_DETAILS = {
    "users_5": {"label": "Até 5 usuários", "user_limit": 5, "monthly_price": Decimal("350.00")},
    "users_10": {"label": "Até 10 usuários", "user_limit": 10, "monthly_price": Decimal("650.00")},
    "users_unlimited": {"label": "Acima de 10 usuários", "user_limit": None, "monthly_price": Decimal("1500.00")},
}


def add_months(start: date, months: int) -> date:
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def company_access_allowed(company: Company) -> bool:
    return company.is_active and (company.plan_expires_on is None or company.plan_expires_on >= date.today())


def company_access_message(company: Company) -> str:
    if not company.is_active:
        return "O acesso desta empresa está bloqueado. Fale com o suporte pelo WhatsApp (71) 99337-2960 para negociar a ativação."
    if company.plan_expires_on and company.plan_expires_on < date.today():
        return "O período de avaliação ou a assinatura desta empresa encerrou. Fale com o suporte pelo WhatsApp (71) 99337-2960 para negociar a ativação do plano."
    return "O acesso desta empresa não está disponível."


def company_subscription_status(company: Company) -> str:
    if not company.is_active:
        return "Bloqueada"
    if company.plan_expires_on and company.plan_expires_on < date.today():
        return "Vencido"
    if company.plan_type == "trial":
        return "Em avaliação"
    if company.plan_type in PLAN_DETAILS:
        return "Ativa"
    return "Sem adesão"


def company_plan_details(company: Company) -> dict:
    if company.plan_type == "trial":
        return {"label": "Avaliação gratuita", "user_limit": None, "monthly_price": Decimal("0.00")}
    return PLAN_DETAILS.get(company.plan_type, {
        "label": "Sem adesão",
        "user_limit": None,
        "monthly_price": Decimal("0.00"),
    })


def plan_type_for_user_count(user_count: int) -> str:
    if user_count <= 5:
        return "users_5"
    if user_count <= 10:
        return "users_10"
    return "users_unlimited"


def ensure_company_schema() -> None:
    inspector = inspect(engine)
    if "companies" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("companies")}
    additions = {
        "registration_document": "VARCHAR(14)",
        "plan_type": "VARCHAR(20) DEFAULT 'legacy'",
        "plan_started_on": "DATE",
        "plan_expires_on": "DATE",
    }
    with engine.begin() as connection:
        for column, data_type in additions.items():
            if column not in columns:
                connection.execute(text(f"ALTER TABLE companies ADD COLUMN {column} {data_type}"))
        legacy_plans = connection.execute(text("SELECT id FROM companies WHERE plan_type IN ('monthly', 'semiannual', 'annual')")).all()
        for (company_id,) in legacy_plans:
            user_count = connection.execute(text("SELECT COUNT(*) FROM users WHERE company_id = :company_id"), {"company_id": company_id}).scalar_one()
            connection.execute(
                text("UPDATE companies SET plan_type = :plan_type WHERE id = :company_id"),
                {"plan_type": plan_type_for_user_count(user_count), "company_id": company_id},
            )


def ensure_client_schema() -> None:
    inspector = inspect(engine)
    if "clients" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("clients")}
    additions = {
        "postal_code": "VARCHAR(9)",
        "address": "VARCHAR(255)",
        "notes": "VARCHAR(1000)",
    }
    with engine.begin() as connection:
        for column, data_type in additions.items():
            if column not in columns:
                connection.execute(text(f"ALTER TABLE clients ADD COLUMN {column} {data_type}"))


def ensure_user_schema() -> None:
    inspector = inspect(engine)
    if "users" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "permissions" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN permissions VARCHAR(255) DEFAULT ''"))


def ensure_payment_schema() -> None:
    inspector = inspect(engine)
    if "payments" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("payments")}
    additions = {
        "installments_applied": "INTEGER DEFAULT 0",
        "reversed_at": "TIMESTAMP",
        "reversal_reason": "VARCHAR(500)",
        "created_at": "TIMESTAMP",
    }
    with engine.begin() as connection:
        for column, data_type in additions.items():
            if column not in columns:
                connection.execute(text(f"ALTER TABLE payments ADD COLUMN {column} {data_type}"))


def ensure_loan_schema() -> None:
    inspector = inspect(engine)
    if "loans" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("loans")}
    if "formula_version" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE loans ADD COLUMN formula_version INTEGER DEFAULT 1"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    ensure_company_schema()
    ensure_client_schema()
    ensure_user_schema()
    ensure_loan_schema()
    ensure_payment_schema()
    bootstrap_superadmin()
    rotate_superadmin_password()
    yield


app = FastAPI(title="CrediFlow API", lifespan=lifespan)
default_frontend_origins = {"https://credflow.up.railway.app"}
configured_frontend_origins = {
    origin.strip()
    for origin in os.getenv("FRONTEND_ORIGIN", "").split(",")
    if origin.strip()
}
frontend_origins = sorted(default_frontend_origins | configured_frontend_origins)
if frontend_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET or "unsafe-local-secret",
    https_only=IS_RAILWAY_DEPLOYMENT,
    same_site="none" if frontend_origins else "lax",
    max_age=43200,
)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/readiness")
def readiness(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ready"}


@app.post("/api/auth/login")
def login(payload: LoginInput, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not password_context.verify(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Usuário bloqueado.")
    if user.role != "superadmin" and (not user.company or not company_access_allowed(user.company)):
        raise HTTPException(status_code=403, detail=company_access_message(user.company) if user.company else "Sua empresa não está disponível.")
    start_session(request, user)
    audit(db, request, user, "Login", "Autenticação")
    db.commit()
    return authenticated_user(user, request)


@app.post("/api/auth/register", status_code=201)
def register_company(payload: RegistrationInput, request: Request, db: Session = Depends(get_db)):
    document = normalize_registration_document(payload.registration_document)
    company_name = payload.company_name.strip()
    email = payload.admin_email.lower()
    if db.scalar(select(Company).where(Company.name == company_name)):
        raise HTTPException(status_code=409, detail="Já existe uma empresa com este nome.")
    if db.scalar(select(Company).where(Company.registration_document == document)):
        raise HTTPException(status_code=409, detail="Este CPF/CNPJ já está cadastrado.")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.")
    trial_starts_on = date.today()
    company = Company(
        name=company_name,
        registration_document=document,
        plan_type="trial",
        plan_started_on=trial_starts_on,
        plan_expires_on=trial_starts_on + timedelta(days=TRIAL_DAYS - 1),
    )
    admin = User(name=payload.admin_name.strip(), email=email, password_hash=password_context.hash(payload.admin_password), role="admin", company=company)
    db.add_all([company, admin])
    db.commit()
    db.refresh(admin)
    start_session(request, admin)
    audit(db, request, admin, "Criação", "Empresa", f"Empresa criada: {company.name}")
    db.commit()
    return authenticated_user(admin, request)


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    if user_id:
        validate_csrf(request)
        try:
            user = db.get(User, uuid.UUID(user_id))
        except ValueError:
            user = None
        if user:
            audit(db, request, user, "Logout", "Autenticação")
            db.commit()
    request.session.clear()


@app.get("/api/auth/me")
def me(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    if not user_id:
        return {"authenticated": False}
    if time.time() - request.session.get("last_activity", 0) >= SESSION_IDLE_TIMEOUT_SECONDS:
        try:
            expired_user = db.get(User, uuid.UUID(user_id))
        except ValueError:
            expired_user = None
        if expired_user:
            audit(db, request, expired_user, "Logout por inatividade", "Autenticação")
            db.commit()
        request.session.clear()
        return {"authenticated": False}
    try:
        user = db.get(User, uuid.UUID(user_id))
    except ValueError:
        user = None
    if not user or not user.is_active:
        request.session.clear()
        return {"authenticated": False}
    if user.role != "superadmin" and (not user.company or not company_access_allowed(user.company)):
        request.session.clear()
        return {"authenticated": False, "accessMessage": company_access_message(user.company) if user.company else "Sua empresa não está disponível."}
    request.session["last_activity"] = time.time()
    return {"authenticated": True, **authenticated_user(user, request)}


@app.get("/api/admin/companies")
def list_companies(_: User = Depends(superadmin), db: Session = Depends(get_db)):
    companies = db.scalars(select(Company).order_by(Company.created_at.desc())).all()
    return [{
        "id": str(item.id),
        "name": item.name,
        "isActive": item.is_active,
        "createdAt": item.created_at.isoformat(),
        "users": len(item.users),
        "clients": len(item.clients),
        "loans": len(item.loans),
        "planType": item.plan_type,
        "planLabel": company_plan_details(item)["label"],
        "userLimit": company_plan_details(item)["user_limit"],
        "monthlyPrice": float(company_plan_details(item)["monthly_price"]),
        "planStartedOn": item.plan_started_on.isoformat() if item.plan_started_on else None,
        "planExpiresOn": item.plan_expires_on.isoformat() if item.plan_expires_on else None,
        "subscriptionStatus": company_subscription_status(item),
    } for item in companies]


def public_company_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "permissions": [item for item in user.permissions.split(",") if item],
        "isActive": user.is_active,
    }


@app.get("/api/users")
def list_users(user: User = Depends(company_admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).where(User.company_id == user.company_id).order_by(User.role, User.name)).all()
    return [public_company_user(item) for item in users]


@app.post("/api/users", status_code=201)
def create_user(payload: CompanyUserInput, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == payload.email.lower())):
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.")
    plan = company_plan_details(user.company)
    total_users = db.scalar(select(func.count()).select_from(User).where(User.company_id == user.company_id)) or 0
    if plan["user_limit"] is not None and total_users >= plan["user_limit"]:
        raise HTTPException(
            status_code=409,
            detail=f"O plano {plan['label']} permite no máximo {plan['user_limit']} usuários. Solicite uma alteração de plano.",
        )
    employee = User(
        company_id=user.company_id,
        name=payload.name.strip(),
        email=payload.email.lower(),
        password_hash=password_context.hash(payload.password),
        role="employee",
        permissions=valid_permissions(payload.permissions),
    )
    db.add(employee)
    db.flush()
    audit(db, request, user, "Criação", "Usuários", f"Funcionário criado: {employee.name}")
    db.commit()
    return public_company_user(employee)


@app.put("/api/users/{user_id}")
def update_user(user_id: uuid.UUID, payload: CompanyUserUpdateInput, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    employee = db.scalar(select(User).where(User.id == user_id, User.company_id == user.company_id, User.role == "employee"))
    if not employee:
        raise HTTPException(status_code=404, detail="Funcionário não encontrado nesta empresa.")
    existing = db.scalar(select(User).where(User.email == payload.email.lower(), User.id != user_id))
    if existing:
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado.")
    employee.name = payload.name.strip()
    employee.email = payload.email.lower()
    employee.permissions = valid_permissions(payload.permissions)
    audit(db, request, user, "Edição", "Usuários", f"Funcionário atualizado: {employee.name}")
    db.commit()
    return public_company_user(employee)


@app.patch("/api/users/{user_id}/status")
def set_user_status(user_id: uuid.UUID, is_active: bool, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    employee = db.scalar(select(User).where(User.id == user_id, User.company_id == user.company_id, User.role == "employee"))
    if not employee:
        raise HTTPException(status_code=404, detail="Funcionário não encontrado nesta empresa.")
    employee.is_active = is_active
    audit(db, request, user, "Ativação" if is_active else "Bloqueio", "Usuários", f"Funcionário: {employee.name}")
    db.commit()
    return {"id": str(employee.id), "isActive": employee.is_active}


@app.post("/api/users/{user_id}/reset-password", status_code=204)
def reset_user_password(user_id: uuid.UUID, payload: PasswordResetInput, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    employee = db.scalar(select(User).where(User.id == user_id, User.company_id == user.company_id, User.role == "employee"))
    if not employee:
        raise HTTPException(status_code=404, detail="Funcionário não encontrado nesta empresa.")
    employee.password_hash = password_context.hash(payload.password)
    audit(db, request, user, "Redefinição de senha", "Usuários", f"Funcionário: {employee.name}")
    db.commit()


@app.delete("/api/users/{user_id}", status_code=204)
def delete_user(user_id: uuid.UUID, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    employee = db.scalar(select(User).where(User.id == user_id, User.company_id == user.company_id, User.role == "employee"))
    if not employee:
        raise HTTPException(status_code=404, detail="Funcionário não encontrado nesta empresa.")
    employee_name = employee.name
    db.delete(employee)
    audit(db, request, user, "Exclusão", "Usuários", f"Funcionário: {employee_name}")
    db.commit()


@app.get("/api/audit-logs")
def list_audit_logs(page: int = 1, page_size: int = 20, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    if page < 1:
        raise HTTPException(status_code=422, detail="A página deve ser maior que zero.")
    page_size = min(max(page_size, 1), 20)
    query = select(AuditLog).where(AuditLog.company_id == user.company_id)
    total = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.company_id == user.company_id)) or 0
    logs = db.scalars(query.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [{
        "id": str(item.id),
        "user": item.user_name,
        "action": item.action,
        "module": item.module,
        "details": item.details,
        "ipAddress": item.ip_address,
        "device": item.device,
        "createdAt": item.created_at.isoformat(),
        } for item in logs],
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": max((total + page_size - 1) // page_size, 1),
    }


@app.post("/api/admin/companies", status_code=201)
def create_company(payload: CompanyInput, _: User = Depends(superadmin), db: Session = Depends(get_db)):
    if db.scalar(select(Company).where(Company.name == payload.name.strip())) or db.scalar(select(User).where(User.email == payload.admin_email.lower())):
        raise HTTPException(status_code=409, detail="Empresa ou e-mail administrador já cadastrado.")
    trial_starts_on = date.today()
    company = Company(
        name=payload.name.strip(),
        plan_type="trial",
        plan_started_on=trial_starts_on,
        plan_expires_on=trial_starts_on + timedelta(days=TRIAL_DAYS - 1),
    )
    admin = User(name=payload.admin_name.strip(), email=payload.admin_email.lower(), password_hash=password_context.hash(payload.admin_password), role="admin", company=company)
    db.add_all([company, admin])
    db.commit()
    return {"id": str(company.id), "name": company.name, "isActive": company.is_active}


@app.put("/api/admin/companies/{company_id}/subscription")
def update_company_subscription(company_id: uuid.UUID, payload: CompanySubscriptionInput, request: Request, user: User = Depends(superadmin), db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    company.plan_type = payload.plan_type
    company.plan_started_on = payload.starts_on
    company.plan_expires_on = add_months(payload.starts_on, PLAN_MONTHS[payload.plan_type]) - timedelta(days=1)
    company.is_active = True
    plan = company_plan_details(company)
    audit(db, request, user, "Adesão de plano", "Empresas", f"{company.name}: {plan['label']} por R$ {plan['monthly_price']}/mês até {company.plan_expires_on.isoformat()}")
    db.commit()
    return {
        "id": str(company.id),
        "planType": company.plan_type,
        "planLabel": plan["label"],
        "userLimit": plan["user_limit"],
        "monthlyPrice": float(plan["monthly_price"]),
        "planStartedOn": company.plan_started_on.isoformat(),
        "planExpiresOn": company.plan_expires_on.isoformat(),
        "isActive": company.is_active,
        "subscriptionStatus": company_subscription_status(company),
    }


@app.patch("/api/admin/companies/{company_id}/status")
def set_company_status(company_id: uuid.UUID, is_active: bool, request: Request, user: User = Depends(superadmin), db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    company.is_active = is_active
    audit(db, request, user, "Ativação" if is_active else "Bloqueio", "Empresas", company.name)
    db.commit()
    return {"id": str(company.id), "isActive": company.is_active}


@app.delete("/api/admin/companies/{company_id}", status_code=204)
def delete_company(company_id: uuid.UUID, request: Request, user: User = Depends(superadmin), db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    company_name = company.name
    db.delete(company)
    audit(db, request, user, "Exclusão", "Empresas", company_name)
    db.commit()


@app.get("/api/data")
def company_data(user: User = Depends(company_user), db: Session = Depends(get_db)):
    settings = company_settings(user.company_id, db)
    can_view_clients = has_permission(user, "clients")
    can_view_portfolio = any(has_permission(user, permission) for permission in {"dashboard", "loans", "payments", "reports", "ranking"})
    can_simulate = has_permission(user, "simulator")
    clients = db.scalars(select(Client).where(Client.company_id == user.company_id).order_by(Client.name)).all() if can_view_clients or can_view_portfolio or can_simulate else []
    loans = db.scalars(select(Loan).where(Loan.company_id == user.company_id).order_by(Loan.created_at.desc())).all() if can_view_portfolio else []
    payments = db.scalars(select(Payment).where(Payment.company_id == user.company_id).order_by(Payment.paid_on.desc(), Payment.created_at.desc())).all() if can_view_portfolio else []
    serialized_clients = []
    for item in clients:
        client = {"id": str(item.id), "name": item.name, "status": "Ativo" if item.is_active else "Inativo"}
        if can_view_clients:
            client.update({"cpf": item.cpf, "phone": item.phone, "postalCode": item.postal_code, "address": item.address, "notes": item.notes})
        serialized_clients.append(client)
    return {"company": {"id": str(user.company.id), "name": user.company.name}, "settings": {"interestRate": float(settings.interest_rate), "lateFeeRate": float(settings.late_fee_rate), "dailyLateRate": float(settings.daily_late_rate)}, "clients": serialized_clients, "loans": [serialize_loan(item) for item in loans], "payments": [{"id": str(item.id), "date": item.paid_on.isoformat(), "client": item.loan.client.name, "contract": item.loan.contract_number, "loanId": str(item.loan_id), "value": float(item.value), "lateCharge": float(item.late_charge), "discount": float(item.discount), "method": item.method, "installmentsApplied": item.installments_applied, "status": "Revertido" if item.reversed_at else "Pago", "reversalReason": item.reversal_reason} for item in payments]}


@app.get("/api/finance")
def get_finance(user: User = Depends(company_admin), db: Session = Depends(get_db)):
    return finance_summary(user.company_id, db)


@app.post("/api/finance/capital", status_code=201)
def add_capital_contribution(payload: CapitalContributionInput, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    contribution = CapitalContribution(company_id=user.company_id, amount=payload.amount, description=payload.description.strip() if payload.description else None, occurred_on=payload.occurred_on)
    db.add(contribution)
    audit(db, request, user, "Aporte de capital", "Financeiro", f"Valor: R$ {payload.amount:.2f}")
    db.commit()
    return finance_summary(user.company_id, db)


@app.put("/api/settings")
def update_settings(payload: SettingsInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "settings")
    settings = company_settings(user.company_id, db)
    settings.interest_rate = payload.interest_rate
    settings.late_fee_rate = payload.late_fee_rate
    settings.daily_late_rate = payload.daily_late_rate
    audit(db, request, user, "Edição", "Configurações", "Regras financeiras atualizadas")
    db.commit()
    return {"interestRate": float(settings.interest_rate), "lateFeeRate": float(settings.late_fee_rate), "dailyLateRate": float(settings.daily_late_rate)}


@app.post("/api/clients", status_code=201)
def create_client(payload: ClientInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "clients")
    document = normalize_registration_document(payload.cpf)
    if db.scalar(select(Client).where(Client.company_id == user.company_id, Client.cpf == document)):
        raise HTTPException(status_code=409, detail="Este CPF/CNPJ já está cadastrado nesta empresa.")
    client = Client(company_id=user.company_id, name=payload.name.strip(), cpf=document, phone=payload.phone, postal_code=normalize_postal_code(payload.postal_code), address=payload.address, notes=payload.notes)
    db.add(client)
    audit(db, request, user, "Criação", "Clientes", f"Cliente: {client.name}")
    db.commit()
    db.refresh(client)
    return {"id": str(client.id), "name": client.name, "cpf": client.cpf, "phone": client.phone, "postalCode": client.postal_code, "address": client.address, "notes": client.notes, "status": "Ativo"}


@app.put("/api/clients/{client_id}")
def update_client(client_id: uuid.UUID, payload: ClientUpdateInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "clients")
    client = db.scalar(select(Client).where(Client.id == client_id, Client.company_id == user.company_id))
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado nesta empresa.")
    document = normalize_registration_document(payload.cpf)
    duplicate = db.scalar(select(Client).where(Client.company_id == user.company_id, Client.cpf == document, Client.id != client.id))
    if duplicate:
        raise HTTPException(status_code=409, detail="Este CPF/CNPJ já está cadastrado nesta empresa.")
    client.name = payload.name.strip()
    client.cpf = document
    client.phone = payload.phone
    client.postal_code = normalize_postal_code(payload.postal_code)
    client.address = payload.address
    client.notes = payload.notes
    audit(db, request, user, "Edição", "Clientes", f"Cliente: {client.name}")
    db.commit()
    return {"id": str(client.id), "name": client.name, "cpf": client.cpf, "phone": client.phone, "postalCode": client.postal_code, "address": client.address, "notes": client.notes, "status": "Ativo" if client.is_active else "Inativo"}


@app.patch("/api/clients/{client_id}/status")
def set_client_status(client_id: uuid.UUID, is_active: bool, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "clients")
    client = db.scalar(select(Client).where(Client.id == client_id, Client.company_id == user.company_id))
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado nesta empresa.")
    client.is_active = is_active
    audit(db, request, user, "Ativação" if is_active else "Bloqueio", "Clientes", f"Cliente: {client.name}")
    db.commit()
    return {"id": str(client.id), "isActive": client.is_active}


@app.delete("/api/clients/{client_id}", status_code=204)
def delete_client(client_id: uuid.UUID, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "clients")
    client = db.scalar(select(Client).where(Client.id == client_id, Client.company_id == user.company_id))
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado nesta empresa.")
    if client.loans:
        raise HTTPException(status_code=409, detail="Não é possível excluir um cliente com empréstimos. Bloqueie o cadastro para preservar o histórico.")
    audit(db, request, user, "Exclusão", "Clientes", f"Cliente: {client.name}")
    db.delete(client)
    db.commit()


@app.post("/api/loans", status_code=201)
def create_loan(payload: LoanInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "loans")
    client = db.scalar(select(Client).where(Client.id == payload.client_id, Client.company_id == user.company_id, Client.is_active.is_(True)))
    if not client:
        raise HTTPException(status_code=404, detail="Cliente ativo não encontrado nesta empresa.")
    loan = Loan(company_id=user.company_id, client_id=client.id, contract_number=f"#{datetime.now().year}-{uuid.uuid4().hex[:6].upper()}", principal=payload.principal, interest_rate=payload.interest_rate, installments_total=payload.installments_total, first_due_date=payload.first_due_date)
    db.add(loan)
    audit(db, request, user, "Criação", "Empréstimos", f"Contrato: {loan.contract_number}")
    db.commit()
    db.refresh(loan)
    return serialize_loan(loan)


@app.put("/api/loans/{loan_id}")
def update_loan(loan_id: uuid.UUID, payload: LoanUpdateInput, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    loan = db.scalar(select(Loan).where(Loan.id == loan_id, Loan.company_id == user.company_id))
    if not loan:
        raise HTTPException(status_code=404, detail="Contrato não encontrado nesta empresa.")
    if loan.payments:
        raise HTTPException(status_code=409, detail="Não é possível editar um contrato que já possui pagamentos.")
    loan.principal = payload.principal
    loan.interest_rate = payload.interest_rate
    loan.installments_total = payload.installments_total
    loan.formula_version = 2
    loan.first_due_date = payload.first_due_date
    audit(db, request, user, "Edição", "Empréstimos", f"Contrato: {loan.contract_number}")
    db.commit()
    return serialize_loan(loan)


@app.delete("/api/loans/{loan_id}", status_code=204)
def delete_loan(loan_id: uuid.UUID, request: Request, user: User = Depends(company_admin), db: Session = Depends(get_db)):
    loan = db.scalar(select(Loan).where(Loan.id == loan_id, Loan.company_id == user.company_id))
    if not loan:
        raise HTTPException(status_code=404, detail="Contrato não encontrado nesta empresa.")
    if loan.payments:
        raise HTTPException(status_code=409, detail="Não é possível excluir um contrato que já possui pagamentos.")
    audit(db, request, user, "Exclusão", "Empréstimos", f"Contrato: {loan.contract_number}")
    db.delete(loan)
    db.commit()


@app.get("/api/loans/{loan_id}/payment-quote")
def get_payment_quote(loan_id: uuid.UUID, paid_on: date, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "payments")
    loan = db.scalar(select(Loan).where(Loan.id == loan_id, Loan.company_id == user.company_id))
    if not loan:
        raise HTTPException(status_code=404, detail="Contrato não encontrado nesta empresa.")
    return payment_quote(loan, paid_on, company_settings(user.company_id, db))


@app.get("/api/loans/{loan_id}/contract-document")
def get_contract_document(loan_id: uuid.UUID, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "loans")
    loan = db.scalar(select(Loan).where(Loan.id == loan_id, Loan.company_id == user.company_id))
    if not loan:
        raise HTTPException(status_code=404, detail="Contrato não encontrado nesta empresa.")
    return contract_document(loan)


@app.post("/api/payments", status_code=201)
def create_payment(payload: PaymentInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "payments")
    loan = db.scalar(select(Loan).where(Loan.id == payload.loan_id, Loan.company_id == user.company_id))
    if not loan:
        raise HTTPException(status_code=404, detail="Contrato não encontrado nesta empresa.")
    settings = company_settings(user.company_id, db)
    remaining_value = payload.value + payload.discount
    installments = 0
    calculated_late_charge = Decimal("0.00")
    while loan.installments_paid + installments < loan.installments_total:
        installment_index = loan.installments_paid + installments
        late_charge = late_charge_due(loan, installment_index, payload.paid_on, settings)
        required_value = installment_due(loan, installment_index) + late_charge
        if remaining_value < required_value:
            break
        remaining_value -= required_value
        calculated_late_charge += late_charge
        installments += 1
    if installments < 1:
        quote = payment_quote(loan, payload.paid_on, settings)
        raise HTTPException(status_code=422, detail=f"O valor informado não cobre a próxima parcela de R$ {quote['totalDue']:.2f}.")
    loan.installments_paid += installments
    db.add(Payment(company_id=user.company_id, loan_id=loan.id, paid_on=payload.paid_on, value=payload.value, late_charge=calculated_late_charge, discount=payload.discount, method=payload.method, installments_applied=installments))
    audit(db, request, user, "Registro", "Pagamentos", f"Contrato: {loan.contract_number}; parcelas: {installments}; encargos: R$ {calculated_late_charge:.2f}")
    db.commit()
    return {"installmentsApplied": installments, "loan": serialize_loan(loan)}


@app.get("/api/payments/{payment_id}/receipt-document")
def get_payment_receipt_document(payment_id: uuid.UUID, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "payments")
    payment = db.scalar(select(Payment).where(Payment.id == payment_id, Payment.company_id == user.company_id))
    if not payment:
        raise HTTPException(status_code=404, detail="Pagamento não encontrado nesta empresa.")
    return payment_receipt_document(payment)


@app.post("/api/payments/{payment_id}/reverse")
def reverse_payment(payment_id: uuid.UUID, payload: PaymentReversalInput, request: Request, user: User = Depends(company_user), db: Session = Depends(get_db)):
    require_permission(user, "payments")
    payment = db.scalar(select(Payment).where(Payment.id == payment_id, Payment.company_id == user.company_id))
    if not payment:
        raise HTTPException(status_code=404, detail="Pagamento não encontrado nesta empresa.")
    if payment.reversed_at:
        raise HTTPException(status_code=409, detail="Este pagamento já foi revertido.")
    if payment.installments_applied < 1:
        raise HTTPException(status_code=409, detail="Pagamentos antigos sem rastreio de parcelas não podem ser revertidos automaticamente.")
    latest_payment = db.scalar(select(Payment).where(Payment.loan_id == payment.loan_id, Payment.reversed_at.is_(None)).order_by(Payment.created_at.desc()))
    if not latest_payment or latest_payment.id != payment.id:
        raise HTTPException(status_code=409, detail="Somente o último pagamento ativo do contrato pode ser revertido.")
    payment.loan.installments_paid -= payment.installments_applied
    payment.reversed_at = datetime.now(timezone.utc)
    payment.reversal_reason = payload.reason.strip()
    audit(db, request, user, "Estorno", "Pagamentos", f"Contrato: {payment.loan.contract_number}; motivo: {payment.reversal_reason}")
    db.commit()
    return {"loan": serialize_loan(payment.loan), "paymentId": str(payment.id), "status": "Revertido"}


@app.get("/")
def frontend():
    return FileResponse(ROOT / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("sist_emprestimo:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=True)
