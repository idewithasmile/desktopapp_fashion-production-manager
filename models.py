from dataclasses import dataclass
from typing import Optional

@dataclass
class ProductInfo:
    id: int
    product_code: str
    product_name: str
    sku: Optional[str]
    status: str
    collection_code: Optional[str]
    collection_name: Optional[str]
    main_fabric: Optional[str]
    fabric_supplier: Optional[str]
    per_unit_qty: float | None
    production_qty: Optional[str]
    factory_name: Optional[str]
    image_data: Optional[bytes]
    progress_pct: int
