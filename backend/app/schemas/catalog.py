"""Menu, category, ingredient and recipe schemas."""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, computed_field

from app.schemas.common import ORMModel


class CategoryOut(ORMModel):
    id: int
    name: str
    slug: str
    description: str = ""
    icon: str = "utensils"


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: Optional[str] = ""
    icon: Optional[str] = "utensils"


class RecipeItemOut(ORMModel):
    id: int
    ingredient_id: int
    quantity: float
    ingredient_name: Optional[str] = None
    unit: Optional[str] = None


class ProductOut(ORMModel):
    id: int
    name: str
    description: str = ""
    category_id: Optional[int] = None
    price: float
    cost_price: float
    image_url: Optional[str] = None
    prep_minutes: int = 10
    is_active: bool
    is_available: bool
    category: Optional[CategoryOut] = None
    recipe_items: List[RecipeItemOut] = []


class RecipeItemIn(BaseModel):
    ingredient_id: int
    quantity: float = Field(gt=0)


class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: Optional[str] = ""
    category_id: Optional[int] = None
    price: float = Field(gt=0)
    cost_price: float = 0
    image_url: Optional[str] = None
    prep_minutes: int = 10
    is_active: bool = True
    is_available: bool = True
    recipe: Optional[List[RecipeItemIn]] = None


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category_id: Optional[int] = None
    price: Optional[float] = Field(default=None, gt=0)
    cost_price: Optional[float] = None
    image_url: Optional[str] = None
    prep_minutes: Optional[int] = None
    is_active: Optional[bool] = None
    is_available: Optional[bool] = None
    recipe: Optional[List[RecipeItemIn]] = None


class IngredientOut(ORMModel):
    id: int
    name: str
    unit: str
    current_stock: float
    min_stock: float
    cost_per_unit: float
    expiry_date: Optional[date] = None
    storage_location: str = "Main Store"
    is_active: bool

    @computed_field
    @property
    def stock_value(self) -> float:
        return round(self.current_stock * self.cost_per_unit, 2)

    @computed_field
    @property
    def is_low_stock(self) -> bool:
        return self.current_stock <= self.min_stock


class IngredientIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    unit: str = Field(min_length=1, max_length=24)
    current_stock: float = 0
    min_stock: float = 0
    cost_per_unit: float = 0
    expiry_date: Optional[date] = None
    storage_location: str = "Main Store"


class IngredientUpdate(BaseModel):
    name: Optional[str] = None
    unit: Optional[str] = None
    min_stock: Optional[float] = None
    cost_per_unit: Optional[float] = None
    expiry_date: Optional[date] = None
    storage_location: Optional[str] = None
    is_active: Optional[bool] = None


class StockAdjustment(BaseModel):
    quantity: float = Field(description="Positive to add stock, negative to remove")
    reason: str = "Manual adjustment"
    unit_cost: Optional[float] = None
