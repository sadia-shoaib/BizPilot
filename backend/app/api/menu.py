"""Menu, category and product endpoints."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.catalog import Category, Product, RecipeItem
from app.models.user import User
from app.schemas.catalog import (
    CategoryIn,
    CategoryOut,
    ProductIn,
    ProductOut,
    ProductUpdate,
    RecipeItemIn,
)
from app.schemas.common import Message
from app.security import get_current_user, require_roles
from app.services.audit import log_action
from app.utils.common import generate_reference

router = APIRouter(prefix="/menu", tags=["Menu"])


def _slug(name: str) -> str:
    return name.strip().lower().replace(" ", "-").replace("&", "and")


def serialize_product(product: Product, is_internal: bool = True) -> dict:
    return {
        "id": product.id,
        "name": product.name,
        "description": product.description,
        "category_id": product.category_id,
        "price": product.price,
        "cost_price": product.cost_price if is_internal else 0.0,
        "image_url": product.image_url,
        "prep_minutes": product.prep_minutes,
        "is_active": product.is_active,
        "is_available": product.is_available,
        "category": (
            {
                "id": product.category.id,
                "name": product.category.name,
                "slug": product.category.slug,
                "description": product.category.description,
                "icon": product.category.icon,
            }
            if product.category
            else None
        ),
        "recipe_items": (
            [
                {
                    "id": item.id,
                    "ingredient_id": item.ingredient_id,
                    "quantity": item.quantity,
                    "ingredient_name": item.ingredient.name if item.ingredient else None,
                    "unit": item.ingredient.unit if item.ingredient else None,
                }
                for item in product.recipe_items
            ]
            if is_internal
            else []
        ),
    }


def _set_recipe(db: Session, product: Product, recipe: list[RecipeItemIn]) -> None:
    db.query(RecipeItem).filter(RecipeItem.product_id == product.id).delete(synchronize_session=False)
    for entry in recipe:
        db.add(RecipeItem(product_id=product.id, ingredient_id=entry.ingredient_id, quantity=entry.quantity))


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.query(Category).order_by(Category.name).all()


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    payload: CategoryIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    slug = _slug(payload.name)
    if db.query(Category).filter((Category.name == payload.name) | (Category.slug == slug)).first():
        raise HTTPException(status_code=409, detail="Category already exists")
    category = Category(name=payload.name, slug=slug, description=payload.description or "", icon=payload.icon or "utensils")
    db.add(category)
    log_action(db, user, "category.created", "category", None, payload.name)
    db.commit()
    db.refresh(category)
    return category


@router.delete("/categories/{category_id}", response_model=Message)
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")
    if db.query(Product).filter(Product.category_id == category_id).count():
        raise HTTPException(status_code=409, detail="Move or delete products in this category first")
    db.delete(category)
    log_action(db, user, "category.deleted", "category", category_id)
    db.commit()
    return Message(detail="Category deleted")


@router.get("/products", response_model=list[ProductOut])
def list_products(
    category_id: Optional[int] = None,
    search: Optional[str] = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Product)
    if category_id:
        query = query.filter(Product.category_id == category_id)
    if search:
        query = query.filter(Product.name.ilike(f"%{search}%"))
    if not include_inactive:
        query = query.filter(Product.is_active.is_(True))
    is_internal = user.role_name in {"admin", "manager", "staff"}
    return [serialize_product(p, is_internal=is_internal) for p in query.order_by(Product.name).all()]


@router.get("/public")
def public_menu(db: Session = Depends(get_db)):
    """Unauthenticated menu preview used by the landing page."""
    products = db.query(Product).filter(Product.is_active.is_(True)).order_by(Product.name).all()
    return {
        "business": "Campus Bites Canteen",
        "items": [
            {
                "name": p.name,
                "category": p.category.name if p.category else "Menu",
                "price": p.price,
                "available": p.is_available,
                "description": p.description,
            }
            for p in products
        ],
    }


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    is_internal = user.role_name in {"admin", "manager", "staff"}
    return serialize_product(product, is_internal=is_internal)


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(
    payload: ProductIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    if payload.category_id and db.get(Category, payload.category_id) is None:
        raise HTTPException(status_code=400, detail="Category not found")
    product = Product(
        name=payload.name,
        description=payload.description or "",
        category_id=payload.category_id,
        price=payload.price,
        cost_price=payload.cost_price or 0,
        image_url=payload.image_url,
        prep_minutes=payload.prep_minutes,
        is_active=payload.is_active,
        is_available=payload.is_available,
    )
    db.add(product)
    db.flush()
    if payload.recipe:
        _set_recipe(db, product, payload.recipe)
    log_action(db, user, "product.created", "product", product.id, product.name)
    db.commit()
    db.refresh(product)
    return serialize_product(product)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    for field in ("name", "description", "category_id", "price", "cost_price", "image_url", "prep_minutes", "is_active", "is_available"):
        value = getattr(payload, field)
        if value is not None:
            setattr(product, field, value)
    if payload.recipe is not None:
        _set_recipe(db, product, payload.recipe)
    log_action(db, user, "product.updated", "product", product.id, product.name)
    db.commit()
    db.refresh(product)
    return serialize_product(product)


@router.delete("/products/{product_id}", response_model=Message)
def deactivate_product(
    product_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    product.is_active = False
    product.is_available = False
    log_action(db, user, "product.deactivated", "product", product.id, product.name)
    db.commit()
    return Message(detail=f"{product.name} removed from the active menu")


@router.post("/products/{product_id}/image", response_model=Message)
async def upload_product_image(
    product_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "manager")),
):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    if file.content_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        raise HTTPException(status_code=400, detail="Only PNG, JPEG, WebP or GIF images are allowed")
    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image must be smaller than 2 MB")
    upload_dir = Path(settings.frontend_dir) / "assets" / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "image.png").suffix.lower() or ".png"
    filename = f"{generate_reference('IMG').lower()}{suffix}"
    (upload_dir / filename).write_bytes(contents)
    product.image_url = f"/assets/uploads/{filename}"
    log_action(db, user, "product.image_uploaded", "product", product.id)
    db.commit()
    return Message(detail=f"/assets/uploads/{filename}")
