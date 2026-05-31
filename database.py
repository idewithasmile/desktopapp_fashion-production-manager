from __future__ import annotations

import os
from datetime import date
from typing import Optional, Callable, Any

from dotenv import load_dotenv, find_dotenv
from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
    func,
    select,
    update,
    or_,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

load_dotenv(find_dotenv(".env"), override=False)
load_dotenv(find_dotenv(".env.local"), override=True)


class Base(DeclarativeBase):
    pass


class Collection(Base):
    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    products: Mapped[list["Product"]] = relationship(back_populates="collection")


class Sprint(Base):
    __tablename__ = "sprints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[Optional[str]] = mapped_column(String(50))

    products: Mapped[list["Product"]] = relationship(back_populates="sprint")


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(64))
    email: Mapped[Optional[str]] = mapped_column(String(255))
    address: Mapped[Optional[str]] = mapped_column(String(255))


class Factory(Base):
    __tablename__ = "factories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    factory_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    factory_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_person: Mapped[Optional[str]] = mapped_column(String(128))
    phone: Mapped[Optional[str]] = mapped_column(String(64))
    email: Mapped[Optional[str]] = mapped_column(String(255))
    address: Mapped[Optional[str]] = mapped_column(String(255))

    products: Mapped[list["Product"]] = relationship(back_populates="factory")
    work_orders: Mapped[list["WorkOrder"]] = relationship(back_populates="factory")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[Optional[str]] = mapped_column(String(100))
    status: Mapped[Optional[str]] = mapped_column(String(50))

    collection_id: Mapped[Optional[int]] = mapped_column(ForeignKey("collections.id"))
    sprint_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sprints.id"))
    factory_id: Mapped[Optional[int]] = mapped_column(ForeignKey("factories.id"))

    planned_qty: Mapped[Optional[int]] = mapped_column(Integer)

    collection: Mapped[Optional[Collection]] = relationship(back_populates="products")
    sprint: Mapped[Optional[Sprint]] = relationship(back_populates="products")
    factory: Mapped[Optional[Factory]] = relationship(back_populates="products")
    work_orders: Mapped[list["WorkOrder"]] = relationship(back_populates="product")
    boms: Mapped[list["ProductBOM"]] = relationship(back_populates="product")


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    material_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    material_name: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id"))
    default_supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id"))


class ProductBOM(Base):
    __tablename__ = "product_boms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id"))
    note: Mapped[Optional[str]] = mapped_column(Text)

    product: Mapped[Product] = relationship(back_populates="boms")
    lines: Mapped[list["ProductBOMLine"]] = relationship(back_populates="bom", cascade="all, delete-orphan")


class ProductBOMLine(Base):
    __tablename__ = "product_bom_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bom_id: Mapped[int] = mapped_column(ForeignKey("product_boms.id"), nullable=False)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), nullable=False)
    per_unit_qty: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    wastage_pct: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    is_main_fabric: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    bom: Mapped[ProductBOM] = relationship(back_populates="lines")
    material: Mapped[Material] = relationship()


class BOMLine(Base):
    __tablename__ = "bom_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), nullable=False)
    qty_per_unit: Mapped[Optional[float]] = mapped_column(Numeric(18, 4))
    unit: Mapped[Optional[str]] = mapped_column(String(20))
    note: Mapped[Optional[str]] = mapped_column(Text)


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wo_no: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    factory_id: Mapped[int] = mapped_column(ForeignKey("factories.id"), nullable=False)
    planned_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_start: Mapped[Optional[date]] = mapped_column(Date)
    planned_end: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[Optional[str]] = mapped_column(String(50))

    product: Mapped[Product] = relationship(back_populates="work_orders")
    factory: Mapped[Factory] = relationship(back_populates="work_orders")


# --- engine/session setup ---
def build_postgres_url() -> str:
    # Prefer full URL if provided
    url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
    if url:
        return url

    host = os.getenv("DB_HOST", "127.0.0.1")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "my_desktop_app")
    user = os.getenv("DB_USER", "admin")
    pwd = os.getenv("DB_PASSWORD", "admin")
    return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{name}"


def create_engine_and_session(echo: bool = False):
    url = build_postgres_url()
    engine = create_engine(url, pool_pre_ping=True, future=True, echo=echo)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, SessionFactory


def migrate_legacy_statuses(session_factory: Callable) -> int:
    mapping = {
        "REJECTED": "IDEA",
        "IDEATION": "IDEA",
        "APPROVED": "PENDING_APPROVAL",
        "COUNTER_SAMPLE": "SAMPLE_SEWING",
        "WAITING_PRODUCTION": "IN_PRODUCTION",
        "MANUFACTURING": "IN_PRODUCTION",
        "ON_SALE": "DONE",
        "DISCONTINUED": "DONE",
    }
    with session_factory() as s:
        count = s.execute(
            select(func.count(Product.id)).where(Product.status.in_(list(mapping.keys())))
        ).scalar_one()
        if not count:
            return 0
        for old, new in mapping.items():
            s.execute(update(Product).where(Product.status == old).values(status=new))
        s.commit()
        return int(count or 0)


def init_db(engine=None, session_factory=None) -> None:
    if engine is None or session_factory is None:
        engine, session_factory = create_engine_and_session()
    Base.metadata.create_all(engine)
    # Add missing Sprint columns on existing databases without dropping data.
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE sprints ADD COLUMN IF NOT EXISTS start_date DATE;"))
            conn.execute(text("ALTER TABLE sprints ADD COLUMN IF NOT EXISTS end_date DATE;"))
            conn.execute(text("ALTER TABLE sprints ADD COLUMN IF NOT EXISTS status VARCHAR(50);"))
    except Exception:
        pass
    try:
        migrate_legacy_statuses(session_factory)
    except Exception:
        pass


class DatabaseManagerPG:
    """
    Transition adapter for app startup while legacy SQL Server widgets are being migrated.
    Intentionally minimal for now.
    """

    supports_legacy_ui = False

    def __init__(self, session_factory: Callable):
        self._Session = session_factory

    def close(self):
        return None

    def auto_update_work_order_statuses(self) -> int:
        return 0

    # ---------- products tab (phase 2, module 1) ----------
    def list_products(self, kw: str | None = None, status: str | None = None, limit: int = 500) -> list[dict]:
        with self._Session() as s:
            stmt = (
                select(Product, Collection, Sprint, Factory)
                .outerjoin(Collection, Product.collection_id == Collection.id)
                .outerjoin(Sprint, Product.sprint_id == Sprint.id)
                .outerjoin(Factory, Product.factory_id == Factory.id)
                .order_by(Product.id.desc())
                .limit(int(limit))
            )

            kw = (kw or "").strip()
            if kw:
                patt = f"%{kw}%"
                stmt = stmt.where(
                    or_(
                        Product.product_code.ilike(patt),
                        Product.product_name.ilike(patt),
                        Product.sku.ilike(patt),
                    )
                )
            if status:
                stmt = stmt.where(Product.status == status)

            rows = s.execute(stmt).all()
            out: list[dict[str, Any]] = []
            for p, c, sp, fac in rows:
                out.append(
                    {
                        "id": p.id,
                        "product_code": p.product_code,
                        "product_name": p.product_name,
                        "sku": p.sku,
                        "status": p.status,
                        "collection_id": p.collection_id,
                        "collection_name": c.name if c else None,
                        "sprint_id": p.sprint_id,
                        "sprint_name": sp.name if sp else None,
                        "factory_id": p.factory_id,
                        "factory_name": fac.factory_name if fac else None,
                        "planned_qty": p.planned_qty,
                    }
                )
            return out

    def get_product(self, product_id: int) -> dict | None:
        with self._Session() as s:
            p = s.get(Product, int(product_id))
            if not p:
                return None
            return {
                "id": p.id,
                "product_code": p.product_code,
                "product_name": p.product_name,
                "sku": p.sku,
                "status": p.status,
                "planned_qty": p.planned_qty,
                "collection_id": p.collection_id,
                "sprint_id": p.sprint_id,
                "factory_id": p.factory_id,
            }

    def create_product(
        self,
        product_code: str,
        product_name: str,
        sku: str | None = None,
        status: str | None = None,
        planned_qty: int | None = None,
    ) -> int:
        code = (product_code or "").strip()
        name = (product_name or "").strip()
        if not code or not name:
            raise ValueError("Thiếu product_code hoặc product_name")

        with self._Session() as s:
            dup = s.execute(select(Product.id).where(Product.product_code == code)).first()
            if dup:
                raise ValueError(f"Mã sản phẩm đã tồn tại: {code}")
            p = Product(
                product_code=code,
                product_name=name,
                sku=(sku or None),
                status=(status or "IDEA"),
                planned_qty=planned_qty,
            )
            s.add(p)
            s.commit()
            s.refresh(p)
            return int(p.id)

    def update_product(self, product_id: int, **fields) -> None:
        with self._Session() as s:
            p = s.get(Product, int(product_id))
            if not p:
                raise ValueError("Không tìm thấy sản phẩm")

            allowed = {
                "product_code",
                "product_name",
                "sku",
                "status",
                "planned_qty",
                "collection_id",
                "sprint_id",
                "factory_id",
            }
            for k, v in fields.items():
                if k in allowed:
                    setattr(p, k, v)

            code = (p.product_code or "").strip()
            name = (p.product_name or "").strip()
            if not code or not name:
                raise ValueError("product_code và product_name không được rỗng")

            dup = s.execute(
                select(Product.id).where(Product.product_code == code, Product.id != p.id)
            ).first()
            if dup:
                raise ValueError(f"Mã sản phẩm đã tồn tại: {code}")

            s.commit()

    def delete_product_by_id(self, product_id: int) -> None:
        with self._Session() as s:
            p = s.get(Product, int(product_id))
            if not p:
                return
            s.delete(p)
            s.commit()

    # ---------- master data: collections ----------
    def list_collections(self, kw: str | None = None) -> list[dict]:
        with self._Session() as s:
            stmt = select(Collection).order_by(Collection.name.asc())
            kw = (kw or "").strip()
            if kw:
                patt = f"%{kw}%"
                stmt = stmt.where(or_(Collection.code.ilike(patt), Collection.name.ilike(patt)))
            rows = s.execute(stmt).scalars().all()
            return [{"id": r.id, "code": r.code, "name": r.name} for r in rows]

    def create_collection(self, code: str, name: str) -> int:
        code = (code or "").strip()
        name = (name or "").strip()
        if not code or not name:
            raise ValueError("Thiếu mã hoặc tên bộ sưu tập")
        with self._Session() as s:
            dup = s.execute(select(Collection.id).where(Collection.code == code)).first()
            if dup:
                raise ValueError(f"Mã bộ sưu tập đã tồn tại: {code}")
            obj = Collection(code=code, name=name)
            s.add(obj)
            s.commit()
            s.refresh(obj)
            return int(obj.id)

    def update_collection(self, collection_id: int, *, code: str | None = None, name: str | None = None) -> None:
        with self._Session() as s:
            obj = s.get(Collection, int(collection_id))
            if not obj:
                raise ValueError("Không tìm thấy bộ sưu tập")
            if code is not None:
                obj.code = (code or "").strip()
            if name is not None:
                obj.name = (name or "").strip()
            if not obj.code or not obj.name:
                raise ValueError("Mã và tên bộ sưu tập không được rỗng")
            dup = s.execute(select(Collection.id).where(Collection.code == obj.code, Collection.id != obj.id)).first()
            if dup:
                raise ValueError(f"Mã bộ sưu tập đã tồn tại: {obj.code}")
            s.commit()

    def delete_collection_by_id(self, collection_id: int) -> None:
        with self._Session() as s:
            obj = s.get(Collection, int(collection_id))
            if not obj:
                return
            # detach products before deleting collection (safe for FK constraints)
            prows = s.execute(select(Product).where(Product.collection_id == obj.id)).scalars().all()
            for p in prows:
                p.collection_id = None
            s.delete(obj)
            s.commit()

    # compatibility aliases used by legacy UI helpers
    def get_collections(self):
        return self.list_collections()

    def collection_create(self, code: str, name: str):
        return self.create_collection(code, name)

    def collection_rename(self, collection_id: int, new_name: str):
        self.update_collection(collection_id, name=new_name)

    def collection_delete(self, collection_id: int):
        self.delete_collection_by_id(collection_id)

    def list_sprints(self) -> list[dict]:
        with self._Session() as s:
            rows = s.execute(select(Sprint).order_by(Sprint.start_date.desc(), Sprint.name.asc())).scalars().all()
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "start_date": r.start_date,
                    "end_date": r.end_date,
                    "status": r.status,
                }
                for r in rows
            ]

    def create_sprint(
        self,
        name: str,
        start_date: date | None = None,
        end_date: date | None = None,
        status: str | None = None,
    ) -> int:
        nm = (name or "").strip()
        if not nm:
            raise ValueError("Thiếu tên sprint")
        with self._Session() as s:
            obj = Sprint(name=nm, start_date=start_date, end_date=end_date, status=(status or None))
            s.add(obj)
            s.commit()
            s.refresh(obj)
            return int(obj.id)

    def update_sprint(self, sprint_id: int, **fields) -> None:
        with self._Session() as s:
            obj = s.get(Sprint, int(sprint_id))
            if not obj:
                raise ValueError("Không tìm thấy sprint")
            allowed = {"name", "start_date", "end_date", "status"}
            for k, v in fields.items():
                if k in allowed:
                    if k == "name":
                        setattr(obj, k, (v or "").strip())
                    else:
                        setattr(obj, k, v if v is not None else None)
            if not (obj.name or "").strip():
                raise ValueError("Tên sprint không được rỗng")
            s.commit()

    def delete_sprint_by_id(self, sprint_id: int) -> None:
        with self._Session() as s:
            obj = s.get(Sprint, int(sprint_id))
            if not obj:
                return
            prows = s.execute(select(Product).where(Product.sprint_id == obj.id)).scalars().all()
            for p in prows:
                p.sprint_id = None
            s.delete(obj)
            s.commit()

    # ---------- master data: factories ----------
    def list_factories(self, kw: str | None = None) -> list[dict]:
        with self._Session() as s:
            stmt = select(Factory).order_by(Factory.factory_name.asc())
            kw = (kw or "").strip()
            if kw:
                patt = f"%{kw}%"
                stmt = stmt.where(
                    or_(
                        Factory.factory_code.ilike(patt),
                        Factory.factory_name.ilike(patt),
                        Factory.contact_person.ilike(patt),
                        Factory.phone.ilike(patt),
                        Factory.email.ilike(patt),
                        Factory.address.ilike(patt),
                    )
                )
            rows = s.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "factory_code": r.factory_code,
                    "factory_name": r.factory_name,
                    "contact_person": r.contact_person,
                    "phone": r.phone,
                    "email": r.email,
                    "address": r.address,
                }
                for r in rows
            ]

    def create_factory(
        self,
        factory_code: str,
        factory_name: str,
        contact_person: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
    ) -> int:
        code = (factory_code or "").strip()
        name = (factory_name or "").strip()
        if not code or not name:
            raise ValueError("Thiếu mã hoặc tên xưởng")
        with self._Session() as s:
            dup = s.execute(select(Factory.id).where(Factory.factory_code == code)).first()
            if dup:
                raise ValueError(f"Mã xưởng đã tồn tại: {code}")
            obj = Factory(
                factory_code=code,
                factory_name=name,
                contact_person=(contact_person or None),
                phone=(phone or None),
                email=(email or None),
                address=(address or None),
            )
            s.add(obj)
            s.commit()
            s.refresh(obj)
            return int(obj.id)

    def update_factory(self, factory_id: int, **fields) -> None:
        with self._Session() as s:
            obj = s.get(Factory, int(factory_id))
            if not obj:
                raise ValueError("Không tìm thấy xưởng")
            allowed = {"factory_code", "factory_name", "contact_person", "phone", "email", "address"}
            for k, v in fields.items():
                if k in allowed:
                    setattr(obj, k, (v or None) if k != "factory_name" and k != "factory_code" else (v or "").strip())
            if not (obj.factory_code or "").strip() or not (obj.factory_name or "").strip():
                raise ValueError("Mã và tên xưởng không được rỗng")
            dup = s.execute(select(Factory.id).where(Factory.factory_code == obj.factory_code, Factory.id != obj.id)).first()
            if dup:
                raise ValueError(f"Mã xưởng đã tồn tại: {obj.factory_code}")
            s.commit()

    def delete_factory_by_id(self, factory_id: int) -> None:
        with self._Session() as s:
            obj = s.get(Factory, int(factory_id))
            if not obj:
                return
            # detach products/work orders to keep delete safe in migration phase
            prows = s.execute(select(Product).where(Product.factory_id == obj.id)).scalars().all()
            for p in prows:
                p.factory_id = None
            wrows = s.execute(select(WorkOrder).where(WorkOrder.factory_id == obj.id)).scalars().all()
            for w in wrows:
                w.factory_id = obj.id  # keep as-is if non-nullable; do not delete silently
            if wrows:
                raise ValueError("Xưởng đang được dùng bởi lệnh sản xuất, chưa thể xóa")
            s.delete(obj)
            s.commit()

    # ---------- master data: suppliers ----------
    def list_suppliers(self, kw: str | None = None) -> list[dict]:
        with self._Session() as s:
            stmt = select(Supplier).order_by(Supplier.supplier_name.asc())
            kw = (kw or "").strip()
            if kw:
                patt = f"%{kw}%"
                stmt = stmt.where(
                    or_(
                        Supplier.supplier_code.ilike(patt),
                        Supplier.supplier_name.ilike(patt),
                        Supplier.phone.ilike(patt),
                        Supplier.email.ilike(patt),
                        Supplier.address.ilike(patt),
                    )
                )
            rows = s.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "supplier_code": r.supplier_code,
                    "supplier_name": r.supplier_name,
                    "phone": r.phone,
                    "email": r.email,
                    "address": r.address,
                }
                for r in rows
            ]

    def create_supplier(
        self,
        supplier_code: str,
        supplier_name: str,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
    ) -> int:
        code = (supplier_code or "").strip()
        name = (supplier_name or "").strip()
        if not code or not name:
            raise ValueError("Thiếu mã hoặc tên nhà cung cấp")
        with self._Session() as s:
            dup = s.execute(select(Supplier.id).where(Supplier.supplier_code == code)).first()
            if dup:
                raise ValueError(f"Mã NCC đã tồn tại: {code}")
            obj = Supplier(
                supplier_code=code,
                supplier_name=name,
                phone=(phone or None),
                email=(email or None),
                address=(address or None),
            )
            s.add(obj)
            s.commit()
            s.refresh(obj)
            return int(obj.id)

    def update_supplier(self, supplier_id: int, **fields) -> None:
        with self._Session() as s:
            obj = s.get(Supplier, int(supplier_id))
            if not obj:
                raise ValueError("Không tìm thấy nhà cung cấp")
            allowed = {"supplier_code", "supplier_name", "phone", "email", "address"}
            for k, v in fields.items():
                if k in allowed:
                    setattr(obj, k, (v or None) if k not in {"supplier_code", "supplier_name"} else (v or "").strip())
            if not (obj.supplier_code or "").strip() or not (obj.supplier_name or "").strip():
                raise ValueError("Mã và tên nhà cung cấp không được rỗng")
            dup = s.execute(select(Supplier.id).where(Supplier.supplier_code == obj.supplier_code, Supplier.id != obj.id)).first()
            if dup:
                raise ValueError(f"Mã NCC đã tồn tại: {obj.supplier_code}")
            s.commit()

    def delete_supplier_by_id(self, supplier_id: int) -> None:
        with self._Session() as s:
            obj = s.get(Supplier, int(supplier_id))
            if not obj:
                return
            prows = s.execute(select(Material).where(or_(Material.supplier_id == obj.id, Material.default_supplier_id == obj.id))).scalars().all()
            if prows:
                raise ValueError("NCC đang được tham chiếu bởi vật tư, chưa thể xóa")
            s.delete(obj)
            s.commit()

    # ---------- work orders ----------
    def list_work_orders(self, sprint_id: int | None = None) -> list[dict]:
        with self._Session() as s:
            stmt = (
                select(WorkOrder, Product, Factory)
                .join(Product, WorkOrder.product_id == Product.id)
                .join(Factory, WorkOrder.factory_id == Factory.id)
                .order_by(WorkOrder.planned_start.asc().nulls_last(), WorkOrder.id.desc())
            )
            if sprint_id is not None:
                if int(sprint_id) < 0:
                    stmt = stmt.where(Product.sprint_id.is_(None))
                else:
                    stmt = stmt.where(Product.sprint_id == int(sprint_id))
            rows = s.execute(stmt).all()
            out: list[dict[str, Any]] = []
            for wo, p, f in rows:
                out.append(
                    {
                        "id": wo.id,
                        "wo_no": wo.wo_no,
                        "product_id": p.id,
                        "product_code": p.product_code,
                        "product_name": p.product_name,
                        "factory_id": f.id,
                        "factory_name": f.factory_name,
                        "planned_qty": wo.planned_qty,
                        "planned_start": wo.planned_start,
                        "planned_end": wo.planned_end,
                        "status": wo.status,
                    }
                )
            return out

    def create_work_order(
        self,
        product_id: int,
        factory_id: int,
        planned_qty: int,
        planned_start: date | None = None,
        planned_end: date | None = None,
        status: str | None = None,
        wo_no: str | None = None,
    ) -> int:
        with self._Session() as s:
            p = s.get(Product, int(product_id))
            f = s.get(Factory, int(factory_id))
            if not p or not f:
                raise ValueError("Thiếu sản phẩm hoặc xưởng")
            code = (wo_no or "").strip()
            if not code:
                from datetime import datetime
                code = f"WO{datetime.now().strftime('%y%m%d%H%M%S')}"
            wo = WorkOrder(
                wo_no=code,
                product_id=p.id,
                factory_id=f.id,
                planned_qty=int(planned_qty),
                planned_start=planned_start,
                planned_end=planned_end,
                status=(status or None),
            )
            s.add(wo)
            s.commit()
            s.refresh(wo)
            return int(wo.id)

    def update_work_order(self, work_order_id: int, **fields) -> None:
        with self._Session() as s:
            wo = s.get(WorkOrder, int(work_order_id))
            if not wo:
                raise ValueError("Không tìm thấy work order")
            allowed = {"planned_qty", "planned_start", "planned_end", "status", "factory_id"}
            for k, v in fields.items():
                if k in allowed:
                    setattr(wo, k, v)
            s.commit()

    def update_work_order_dates(self, work_order_id: int, planned_start: date, planned_end: date) -> None:
        with self._Session() as s:
            wo = s.get(WorkOrder, int(work_order_id))
            if not wo:
                raise ValueError("Không tìm thấy work order")
            wo.planned_start = planned_start
            wo.planned_end = planned_end
            s.commit()

    def delete_work_order_by_id(self, work_order_id: int) -> None:
        with self._Session() as s:
            wo = s.get(WorkOrder, int(work_order_id))
            if not wo:
                return
            s.delete(wo)
            s.commit()

    # ---------- shared helpers for BOM/Kanban ----------
    def list_products_basic(self) -> list[dict]:
        with self._Session() as s:
            rows = s.execute(select(Product).order_by(Product.product_code.asc())).scalars().all()
            return [{"id": r.id, "product_code": r.product_code, "product_name": r.product_name} for r in rows]

    def product_id_by_code(self, code: str) -> int | None:
        with self._Session() as s:
            row = s.execute(select(Product.id).where(Product.product_code == (code or "").strip())).first()
            return int(row[0]) if row else None

    def list_materials(self) -> list[dict]:
        with self._Session() as s:
            rows = s.execute(select(Material).order_by(Material.material_name.asc())).scalars().all()
            return [
                {
                    "id": r.id,
                    "material_code": r.material_code,
                    "material_name": r.material_name,
                    "material_type": None,
                    "unit": None,
                    "default_supplier_id": r.default_supplier_id,
                }
                for r in rows
            ]

    def material_by_code(self, material_code: str) -> dict | None:
        code = (material_code or "").strip()
        with self._Session() as s:
            m = s.execute(select(Material).where(Material.material_code == code)).scalar_one_or_none()
            if not m:
                return None
            return {
                "id": m.id,
                "material_code": m.material_code,
                "material_name": m.material_name,
                "material_type": None,
                "unit": None,
            }

    # ---------- BOM ----------
    def get_max_bom_version(self, product_code: str) -> int:
        with self._Session() as s:
            pid = self.product_id_by_code(product_code)
            if not pid:
                return 0
            val = s.execute(
                select(func.coalesce(func.max(ProductBOM.version_no), 0)).where(ProductBOM.product_id == int(pid))
            ).scalar_one()
            return int(val or 0)

    def view_product_bom_lines(self, product_code: str) -> list[dict]:
        """
        ORM equivalent of legacy v_product_bom_lines via joins:
        products -> active product_boms -> product_bom_lines -> materials (+ default supplier)
        """
        with self._Session() as s:
            stmt = (
                select(ProductBOMLine, Material, Supplier)
                .join(ProductBOM, ProductBOMLine.bom_id == ProductBOM.id)
                .join(Product, ProductBOM.product_id == Product.id)
                .join(Material, ProductBOMLine.material_id == Material.id)
                .outerjoin(Supplier, Supplier.id == Material.default_supplier_id)
                .where(Product.product_code == (product_code or "").strip(), ProductBOM.is_active.is_(True))
                .order_by(ProductBOMLine.is_main_fabric.desc(), Material.material_name.asc())
            )
            rows = s.execute(stmt).all()
            out: list[dict[str, Any]] = []
            for bl, m, sup in rows:
                out.append(
                    {
                        "material_code": m.material_code,
                        "material_name": m.material_name,
                        "material_type": None,
                        "unit": None,
                        "per_unit_qty": float(bl.per_unit_qty or 0),
                        "wastage_pct": float(bl.wastage_pct or 0),
                        "is_main_fabric": bool(bl.is_main_fabric),
                        "fabric_supplier_name": (sup.supplier_name if sup else None),
                    }
                )
            return out

    def product_bom(self, product_code: str) -> list[dict]:
        return self.view_product_bom_lines(product_code)

    def active_bom_lines_of(self, product_code: str) -> list[dict]:
        return self.view_product_bom_lines(product_code)

    def save_product_bom(self, product_code: str, lines: list[dict], note: str | None = None) -> int:
        code = (product_code or "").strip()
        if not code:
            raise ValueError("Thiếu mã sản phẩm")
        if not lines:
            raise ValueError("BOM trống")

        with self._Session() as s:
            p = s.execute(select(Product).where(Product.product_code == code)).scalar_one_or_none()
            if not p:
                raise ValueError(f"Không tìm thấy sản phẩm: {code}")

            main_count = sum(1 for x in lines if bool(x.get("is_main_fabric")))
            if main_count != 1:
                raise ValueError("Phải chọn đúng 1 dòng vải chính")

            max_ver = int(
                s.execute(
                    select(func.coalesce(func.max(ProductBOM.version_no), 0)).where(ProductBOM.product_id == p.id)
                ).scalar_one()
                or 0
            )
            next_ver = max_ver + 1

            for old in s.execute(
                select(ProductBOM).where(ProductBOM.product_id == p.id, ProductBOM.is_active.is_(True))
            ).scalars().all():
                old.is_active = False

            bom = ProductBOM(product_id=p.id, version_no=next_ver, is_active=True, note=(note or None))
            s.add(bom)
            s.flush()

            seen = set()
            for row in lines:
                mcode = (row.get("material_code") or "").strip()
                if not mcode:
                    continue
                if mcode in seen:
                    raise ValueError(f"Trùng NVL: {mcode}")
                seen.add(mcode)

                mat = s.execute(select(Material).where(Material.material_code == mcode)).scalar_one_or_none()
                if not mat:
                    raise ValueError(f"Không tìm thấy vật tư: {mcode}")
                s.add(
                    ProductBOMLine(
                        bom_id=bom.id,
                        material_id=mat.id,
                        per_unit_qty=float(row.get("per_unit_qty") or 0),
                        wastage_pct=float(row.get("wastage_pct") or 0),
                        is_main_fabric=bool(row.get("is_main_fabric")),
                    )
                )

            s.commit()
            return int(bom.id)

    # compatibility name used by legacy code paths
    def bom_upsert(self, product_code: str, version_no: int, supplier_id: int | None, note: str | None, lines: list[dict]):
        _ = version_no, supplier_id
        self.save_product_bom(product_code, lines, note=note)

    def bom_demand_summary(self, product_code: str, production_qty: float) -> list[dict]:
        rows = self.view_product_bom_lines(product_code)
        out = []
        for r in rows:
            per_unit = float(r.get("per_unit_qty") or 0)
            wastage = float(r.get("wastage_pct") or 0) / 100.0
            # Business formula (must match legacy):
            # Demand = Per_Unit_Qty * Production_Qty * (1 + Wastage_Pct)
            demand = per_unit * float(production_qty or 0) * (1.0 + wastage)
            out.append(
                {
                    "material_code": r.get("material_code"),
                    "material_name": r.get("material_name"),
                    "unit": r.get("unit"),
                    "per_unit_qty": per_unit,
                    "wastage_pct": float(r.get("wastage_pct") or 0),
                    "demand": float(round(demand, 4)),
                }
            )
        return out

    # ---------- Kanban ----------
    def kanban_products(
        self,
        collection_id: int | None = None,
        sprint_id: int | None = None,
        status_codes: list[str] | None = None,
    ) -> list[dict]:
        with self._Session() as s:
            stmt = (
                select(Product, Collection, Sprint, Factory)
                .outerjoin(Collection, Product.collection_id == Collection.id)
                .outerjoin(Sprint, Product.sprint_id == Sprint.id)
                .outerjoin(Factory, Product.factory_id == Factory.id)
                .order_by(Product.status.asc(), Product.product_code.asc())
            )

            if collection_id is not None:
                stmt = stmt.where(Product.collection_id == int(collection_id))
            if sprint_id is not None:
                if int(sprint_id) < 0:
                    stmt = stmt.where(Product.sprint_id.is_(None))
                else:
                    stmt = stmt.where(Product.sprint_id == int(sprint_id))
            if status_codes:
                stmt = stmt.where(Product.status.in_(list(status_codes)))

            rows = s.execute(stmt).all()
            out: list[dict[str, Any]] = []
            for p, c, sp, fac in rows:
                main = s.execute(
                    select(ProductBOMLine, Material, Supplier)
                    .join(ProductBOM, ProductBOMLine.bom_id == ProductBOM.id)
                    .join(Material, ProductBOMLine.material_id == Material.id)
                    .outerjoin(Supplier, Supplier.id == Material.default_supplier_id)
                    .where(ProductBOM.product_id == p.id, ProductBOM.is_active.is_(True), ProductBOMLine.is_main_fabric.is_(True))
                    .limit(1)
                ).first()

                main_fabric = None
                fabric_supplier_name = None
                per_unit_qty = None
                if main:
                    bl, mat, sup = main
                    main_fabric = mat.material_name
                    fabric_supplier_name = sup.supplier_name if sup else None
                    per_unit_qty = float(bl.per_unit_qty or 0)

                planned_qty = s.execute(
                    select(WorkOrder.planned_qty)
                    .where(WorkOrder.product_id == p.id)
                    .order_by(WorkOrder.id.desc())
                    .limit(1)
                ).scalar_one_or_none()

                out.append(
                    {
                        "id": p.id,
                        "product_code": p.product_code,
                        "product_name": p.product_name,
                        "sku": p.sku,
                        "status": p.status,
                        "progress_pct": 0,
                        "collection_id": p.collection_id,
                        "collection_code": c.code if c else None,
                        "collection_name": c.name if c else None,
                        "sprint_id": p.sprint_id,
                        "sprint_name": sp.name if sp else None,
                        "main_fabric": main_fabric,
                        "fabric_supplier_name": fabric_supplier_name,
                        "per_unit_qty": per_unit_qty,
                        "production_qty": planned_qty,
                        "factory_name": fac.factory_name if fac else None,
                        "image_data": None,
                    }
                )
            return out

    def set_product_status_by_id(self, product_id: int, new_status: str) -> None:
        with self._Session() as s:
            p = s.get(Product, int(product_id))
            if not p:
                raise ValueError("Không tìm thấy sản phẩm")
            p.status = (new_status or "").strip()
            s.commit()

    def collection_product_counts(self) -> dict[int, int]:
        with self._Session() as s:
            rows = s.execute(
                select(Collection.id, func.count(Product.id))
                .outerjoin(Product, Product.collection_id == Collection.id)
                .group_by(Collection.id)
            ).all()
            return {int(cid): int(n or 0) for cid, n in rows}
