"""Realistic demo data for Campus Bites, a fictional university canteen.

Running this module seeds 45 days of completed sales, a coherent 7-day inventory
ledger, suppliers with competing quotes, purchase orders in several states and
agent activity history. All randomness is seeded so demos are reproducible.
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.database import Base, SessionLocal, engine
from app.models.base import (
    AgentName,
    ApprovalStatus,
    OrderStatus,
    POStatus,
    PaymentStatus,
    Priority,
    RecommendationStatus,
    RoleName,
    WorkflowStatus,
)
from app.models.catalog import Category, Ingredient, Product, RecipeItem
from app.models.finance import Expense
from app.models.intelligence import (
    AgentActivity,
    AIRecommendation,
    ApprovalRequest,
    DemandForecast,
    WorkflowExecution,
)
from app.models.inventory import InventoryMovement
from app.models.procurement import PurchaseOrder, PurchaseOrderItem, Supplier, SupplierProduct
from app.models.sales import Customer, Order, OrderItem, Payment, SalesRecord
from app.models.system import BusinessSetting, CustomerFeedback, Notification
from app.models.user import AuditLog, Role, User
from app.security import hash_password
from app.services import forecasting, insights
from app.utils.common import money

RNG = random.Random(42)

PRODUCT_SPECS = [
    # name, category, price, cost, base units/day, prep minutes
    ("Chicken Roll", "Fast Food", 220, 95, 30, 8),
    ("Zinger Burger", "Fast Food", 350, 165, 18, 12),
    ("Club Sandwich", "Snacks", 300, 135, 12, 10),
    ("Fries", "Snacks", 150, 45, 22, 6),
    ("Chicken Biryani", "Meals", 280, 130, 20, 15),
    ("Tea", "Beverages", 60, 18, 30, 3),
    ("Coffee", "Beverages", 180, 55, 12, 5),
    ("Fresh Juice", "Beverages", 120, 40, 10, 4),
    ("Chocolate Brownie", "Desserts", 150, 50, 6, 5),
]

CATEGORY_ICONS = {
    "Fast Food": "sandwich",
    "Snacks": "cookie",
    "Beverages": "coffee",
    "Meals": "utensils",
    "Desserts": "cake",
}

INGREDIENT_SPECS = [
    # name, unit, current stock, min stock, cost/unit, expiry offset
    ("Chicken", "kg", 9.0, 18.0, 455, None),
    ("Flour", "kg", 30.0, 15.0, 118, None),
    ("Wrappers", "pcs", 22.0, 25.0, 14, None),
    ("Cooking Oil", "litres", 12.0, 8.0, 470, None),
    ("Rice", "kg", 26.0, 15.0, 215, None),
    ("Burger Buns", "pcs", 45.0, 30.0, 42, 4),
    ("Bread Slices", "pcs", 60.0, 40.0, 11, 3),
    ("Cheese", "kg", 3.2, 2.0, 1170, 6),
    ("Potatoes", "kg", 18.0, 12.0, 92, None),
    ("Tea Leaves", "kg", 2.4, 1.5, 880, None),
    ("Coffee Beans", "kg", 1.4, 1.0, 2450, None),
    ("Milk", "litres", 14.0, 10.0, 180, 2),
    ("Sugar", "kg", 7.0, 5.0, 138, None),
    ("Fruit Pulp", "litres", 6.0, 4.0, 350, 7),
    ("Sauces", "litres", 4.5, 3.0, 405, None),
    ("Packaging", "pcs", 380.0, 250.0, 8, None),
    ("Lettuce", "kg", 2.5, 3.0, 205, 2),
    ("Chocolate", "kg", 2.2, 1.5, 990, None),
    ("Eggs", "pcs", 30.0, 24.0, 26, 4),
    ("Butter", "kg", 2.4, 1.5, 900, 10),
]

RECIPES = {
    "Chicken Roll": [("Chicken", 0.12), ("Wrappers", 1), ("Cooking Oil", 0.02), ("Sauces", 0.02), ("Packaging", 1)],
    "Zinger Burger": [("Chicken", 0.15), ("Burger Buns", 1), ("Cooking Oil", 0.03), ("Lettuce", 0.02), ("Sauces", 0.03), ("Packaging", 1)],
    "Club Sandwich": [("Bread Slices", 3), ("Chicken", 0.10), ("Cheese", 0.02), ("Lettuce", 0.03), ("Eggs", 0.5), ("Packaging", 1)],
    "Fries": [("Potatoes", 0.25), ("Cooking Oil", 0.05), ("Packaging", 1)],
    "Chicken Biryani": [("Rice", 0.20), ("Chicken", 0.18), ("Cooking Oil", 0.03), ("Packaging", 1)],
    "Tea": [("Tea Leaves", 0.005), ("Milk", 0.08), ("Sugar", 0.01)],
    "Coffee": [("Coffee Beans", 0.015), ("Milk", 0.10), ("Sugar", 0.01)],
    "Fresh Juice": [("Fruit Pulp", 0.15), ("Sugar", 0.005), ("Packaging", 1)],
    "Chocolate Brownie": [("Chocolate", 0.04), ("Flour", 0.05), ("Butter", 0.03), ("Eggs", 1), ("Sugar", 0.03), ("Packaging", 1)],
}

SUPPLIER_SPECS = [
    # name, contact, phone, email, address, lead days, rating
    ("FreshFarm Supplies", "Imran Ali", "+92 321 1112233", "orders@freshfarm.pk", "Sabzi Mandi, Lahore", 1, 4.7),
    ("Metro Wholesale", "Sana Khan", "+92 300 4455667", "sales@metrowholesale.pk", "Ferozepur Road, Lahore", 2, 4.4),
    ("Prime Foods Co", "Bilal Ahmed", "+92 333 7788990", "supply@primefoods.pk", "Industrial Estate, Kot Lakhpat", 3, 4.1),
    ("CheapMart Trading", "Usman Tariq", "+92 345 2211009", "info@cheapmart.pk", "Badami Bagh, Lahore", 4, 3.6),
]

SUPPLIER_PRICES = {
    "FreshFarm Supplies": {"Chicken": 470, "Potatoes": 95, "Lettuce": 210, "Eggs": 26, "Milk": 190},
    "Metro Wholesale": {"Flour": 115, "Cooking Oil": 470, "Rice": 215, "Sugar": 135, "Tea Leaves": 880, "Coffee Beans": 2450, "Milk": 175, "Butter": 880, "Cheese": 1150},
    "Prime Foods Co": {"Wrappers": 14, "Burger Buns": 42, "Bread Slices": 11, "Cheese": 1180, "Sauces": 410, "Packaging": 7.5, "Butter": 920, "Chocolate": 980},
    "CheapMart Trading": {"Chicken": 430, "Wrappers": 12.5, "Cooking Oil": 455, "Rice": 200, "Packaging": 7, "Burger Buns": 39, "Flour": 110, "Chocolate": 950},
}

CUSTOMER_NAMES = [
    "Ayesha Malik", "Hamza Sheikh", "Zara Iqbal", "Ali Raza", "Fatima Noor",
    "Bilal Hussain", "Maryam Aslam", "Usman Javed", "Hira Shahid", "Danish Qureshi",
]

WEEKDAY_MULTIPLIER = {0: 1.06, 1: 1.0, 2: 1.02, 3: 1.05, 4: 1.18, 5: 0.62, 6: 0.55}


def _now() -> datetime:
    return datetime.utcnow()


def seed_all(db: Session) -> dict:
    RNG.seed(42)
    today = date.today()
    now = datetime.utcnow()

    # ---- roles & users -----------------------------------------------------
    roles = {}
    for name, description in [
        (RoleName.ADMIN, "Business owner with full access"),
        (RoleName.MANAGER, "Operations manager"),
        (RoleName.STAFF, "Counter and kitchen staff"),
        (RoleName.CUSTOMER, "Canteen customer"),
    ]:
        role = Role(name=name.value, description=description)
        db.add(role)
        roles[name.value] = role
    db.flush()

    user_specs = [
        ("Ayesha Rahman", "admin@bizpilot.app", "Admin123!", RoleName.ADMIN),
        ("Hamza Iqbal", "manager@bizpilot.app", "Manager123!", RoleName.MANAGER),
        ("Bilal Khan", "staff@bizpilot.app", "Staff123!", RoleName.STAFF),
        ("Zara Ahmed", "customer@bizpilot.app", "Customer123!", RoleName.CUSTOMER),
    ]
    users: Dict[str, User] = {}
    for full_name, email, password, role_name in user_specs:
        user = User(
            email=email,
            full_name=full_name,
            hashed_password=hash_password(password),
            role_id=roles[role_name.value].id,
            phone="+92 300 1234567",
        )
        db.add(user)
        users[role_name.value] = user
    db.flush()

    # ---- categories & products --------------------------------------------
    categories = {}
    for name, icon in CATEGORY_ICONS.items():
        category = Category(name=name, slug=name.lower().replace(" ", "-"), icon=icon)
        db.add(category)
        categories[name] = category
    db.flush()

    ingredients: Dict[str, Ingredient] = {}
    for name, unit, stock, minimum, cost, expiry_offset in INGREDIENT_SPECS:
        ingredient = Ingredient(
            name=name,
            unit=unit,
            current_stock=stock,
            min_stock=minimum,
            cost_per_unit=cost,
            expiry_date=(today + timedelta(days=expiry_offset)) if expiry_offset is not None else None,
        )
        db.add(ingredient)
        ingredients[name] = ingredient
    db.flush()

    products: Dict[str, Product] = {}
    product_specs = {}
    for name, category_name, price, cost, base_units, prep in PRODUCT_SPECS:
        product = Product(
            name=name,
            description=f"Freshly prepared {name.lower()} from the Campus Bites kitchen.",
            category_id=categories[category_name].id,
            price=price,
            cost_price=cost,
            prep_minutes=prep,
            is_active=True,
            is_available=True,
        )
        db.add(product)
        products[name] = product
        product_specs[name] = base_units
    db.flush()

    for product_name, recipe in RECIPES.items():
        for ingredient_name, quantity in recipe:
            db.add(
                RecipeItem(
                    product_id=products[product_name].id,
                    ingredient_id=ingredients[ingredient_name].id,
                    quantity=quantity,
                )
            )
    db.flush()

    # ---- suppliers ---------------------------------------------------------
    suppliers: Dict[str, Supplier] = {}
    for name, contact, phone, email, address, lead, rating in SUPPLIER_SPECS:
        supplier = Supplier(
            name=name,
            contact_name=contact,
            phone=phone,
            email=email,
            address=address,
            lead_time_days=lead,
            rating=rating,
        )
        db.add(supplier)
        suppliers[name] = supplier
    db.flush()

    for supplier_name, prices in SUPPLIER_PRICES.items():
        for ingredient_name, price in prices.items():
            db.add(
                SupplierProduct(
                    supplier_id=suppliers[supplier_name].id,
                    ingredient_id=ingredients[ingredient_name].id,
                    unit_price=price,
                    min_order_quantity=5 if ingredients[ingredient_name].unit == "kg" else 20,
                    lead_time_days=suppliers[supplier_name].lead_time_days,
                    in_stock=True,
                )
            )
    db.flush()

    # ---- customers ---------------------------------------------------------
    customers: List[Customer] = []
    for index, name in enumerate(CUSTOMER_NAMES[:6]):
        linked_user = users["customer"] if index == 0 else None
        customer = Customer(
            user_id=linked_user.id if linked_user else None,
            name=name,
            phone=f"+92 301 555{index:04d}",
            email=f"{name.split()[0].lower()}@student.university.edu",
        )
        db.add(customer)
        customers.append(customer)
        if linked_user:
            linked_user.full_name = name
    db.flush()

    # ---- order history -----------------------------------------------------
    orders_created = 0
    item_count = 0
    sales_by_day: Dict[date, List[Order]] = {}
    consumption_by_day: Dict[date, Dict[int, float]] = {}
    unit_lookup = {name: (products[name], specs) for name, specs in product_specs.items()}

    for day_index in range(45):
        day = today - timedelta(days=44 - day_index)
        weekday = day.weekday()
        growth = 1 + day_index * 0.004
        order_count = 22 + RNG.randint(-2, 4)
        day_orders: List[Order] = []
        is_today = day == today

        # decide per-product units for the day
        allocations: List[tuple[Product, int]] = []
        for name, base_units in product_specs.items():
            units = base_units * WEEKDAY_MULTIPLIER[weekday] * growth * RNG.uniform(0.86, 1.14)
            allocations.append((products[name], max(0, int(round(units)))))

        buckets: List[List[tuple[Product, int]]] = [[] for _ in range(order_count)]
        for product, total_units in allocations:
            remaining = total_units
            while remaining > 0:
                chunk = min(remaining, RNG.choice([1, 1, 2, 2, 3, 4, 5, 6]))
                buckets[RNG.randrange(order_count)].append((product, chunk))
                remaining -= chunk

        completed_today = 0
        for order_index, bucket in enumerate(buckets):
            if not bucket:
                continue
            minute_seed = RNG.randint(8 * 60, 19 * 60)
            created_at = datetime.combine(day, time(hour=minute_seed // 60, minute=minute_seed % 60))
            customer = RNG.choice(customers) if RNG.random() < 0.55 else None
            if is_today:
                if completed_today < 9:
                    status = OrderStatus.COMPLETED.value
                    completed_today += 1
                else:
                    status = RNG.choice(
                        [OrderStatus.PENDING.value, OrderStatus.CONFIRMED.value, OrderStatus.PREPARING.value, OrderStatus.READY.value]
                    )
            else:
                status = (
                    OrderStatus.CANCELLED.value
                    if RNG.random() < 0.025
                    else OrderStatus.COMPLETED.value
                )
            discount = money(sum(product.price * qty for product, qty in bucket) * 0.05) if RNG.random() < 0.08 else 0.0
            subtotal = money(sum(product.price * qty for product, qty in bucket))
            total = money(subtotal - discount)
            order = Order(
                order_number=f"ORD{day:%y%m%d}{order_index:03d}",
                customer_id=customer.id if customer else None,
                customer_name=customer.name if customer else "Walk-in customer",
                status=status,
                payment_status=(
                    PaymentStatus.PAID.value if status == OrderStatus.COMPLETED.value else PaymentStatus.UNPAID.value
                ),
                order_type=RNG.choice(["dine_in", "takeaway", "takeaway"]),
                subtotal=subtotal,
                discount=discount,
                total=total,
                created_by=users["staff"].id,
                created_at=created_at,
                updated_at=created_at,
                completed_at=created_at + timedelta(minutes=RNG.randint(5, 18))
                if status == OrderStatus.COMPLETED.value
                else None,
            )
            db.add(order)
            db.flush()
            cogs = 0.0
            day_consumption = consumption_by_day.setdefault(day, {})
            for product, qty in bucket:
                db.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=product.id,
                        product_name=product.name,
                        quantity=qty,
                        unit_price=product.price,
                        line_total=money(product.price * qty),
                    )
                )
                item_count += 1
                for ingredient_name, per_unit in RECIPES[product.name]:
                    ingredient = ingredients[ingredient_name]
                    required = per_unit * qty
                    cogs += required * ingredient.cost_per_unit
                    if status == OrderStatus.COMPLETED.value:
                        day_consumption[ingredient.id] = day_consumption.get(ingredient.id, 0.0) + required
            if status == OrderStatus.COMPLETED.value:
                db.add(
                    Payment(
                        order_id=order.id,
                        amount=total,
                        method=RNG.choice(["cash", "cash", "card", "wallet"]),
                        status="paid",
                        created_at=created_at,
                    )
                )
                db.add(
                    SalesRecord(
                        order_id=order.id,
                        sale_date=day,
                        revenue=total,
                        cost=money(cogs),
                        profit=money(total - cogs),
                        item_count=sum(qty for _, qty in bucket),
                        created_at=created_at,
                    )
                )
            day_orders.append(order)
            orders_created += 1
        sales_by_day[day] = day_orders

    db.flush()

    # ---- purchase orders ---------------------------------------------------
    received_po = PurchaseOrder(
        po_number=f"PO{(today - timedelta(days=7)):%y%m%d}001",
        supplier_id=suppliers["Metro Wholesale"].id,
        status=POStatus.RECEIVED.value,
        requested_by=users["manager"].id,
        approved_by=users["admin"].id,
        subtotal=13725.0,
        total=13725.0,
        notes="Weekly dry goods replenishment.",
        expected_delivery=datetime.combine(today - timedelta(days=7), time(10, 0)),
        received_at=datetime.combine(today - timedelta(days=6), time(9, 30)),
        approved_at=datetime.combine(today - timedelta(days=7), time(15, 0)),
        created_at=datetime.combine(today - timedelta(days=7), time(14, 0)),
    )
    db.add(received_po)
    db.flush()
    received_items = [
        ("Flour", 20, 115), ("Cooking Oil", 10, 470), ("Rice", 15, 215), ("Milk", 20, 175),
    ]
    for name, qty, price in received_items:
        db.add(
            PurchaseOrderItem(
                purchase_order_id=received_po.id,
                ingredient_id=ingredients[name].id,
                ordered_quantity=qty,
                received_quantity=qty,
                unit_price=price,
                line_total=money(qty * price),
            )
        )
    db.flush()
    db.add(
        Expense(
            category="Procurement",
            description=f"Stock received against {received_po.po_number}",
            amount=13725.0,
            expense_date=today - timedelta(days=6),
            supplier_id=suppliers["Metro Wholesale"].id,
            purchase_order_id=received_po.id,
            created_by=users["manager"].id,
        )
    )

    ordered_po = PurchaseOrder(
        po_number=f"PO{(today - timedelta(days=2)):%y%m%d}002",
        supplier_id=suppliers["FreshFarm Supplies"].id,
        status=POStatus.ORDERED.value,
        requested_by=users["manager"].id,
        approved_by=users["admin"].id,
        subtotal=3120.0,
        total=3120.0,
        notes="Eggs replenishment.",
        expected_delivery=datetime.combine(today, time(11, 0)),
        approved_at=datetime.combine(today - timedelta(days=2), time(10, 0)),
        created_at=datetime.combine(today - timedelta(days=2), time(9, 30)),
    )
    db.add(ordered_po)
    db.flush()
    db.add(
        PurchaseOrderItem(
            purchase_order_id=ordered_po.id,
            ingredient_id=ingredients["Eggs"].id,
            ordered_quantity=120,
            unit_price=26,
            line_total=3120.0,
        )
    )

    pending_po = PurchaseOrder(
        po_number=f"PO{(today - timedelta(days=1)):%y%m%d}003",
        supplier_id=suppliers["Prime Foods Co"].id,
        status=POStatus.PENDING_APPROVAL.value,
        requested_by=users["manager"].id,
        subtotal=2250.0,
        total=2250.0,
        notes="Prepared by the Procurement Agent: packaging stock below reorder point.",
        expected_delivery=datetime.combine(today + timedelta(days=2), time(12, 0)),
        created_at=datetime.combine(today - timedelta(days=1), time(16, 10)),
        created_by_agent=AgentName.PROCUREMENT.value,
    )
    db.add(pending_po)
    db.flush()
    db.add(
        PurchaseOrderItem(
            purchase_order_id=pending_po.id,
            ingredient_id=ingredients["Packaging"].id,
            ordered_quantity=300,
            unit_price=7.5,
            line_total=2250.0,
        )
    )
    db.add(
        ApprovalRequest(
            request_type="purchase_order",
            reference_id=pending_po.id,
            title=f"Purchase order {pending_po.po_number} · Prime Foods Co",
            summary="300 pcs packaging for 2250. Expected delivery in 3 days.",
            payload={
                "po_number": pending_po.po_number,
                "supplier": "Prime Foods Co",
                "total": 2250.0,
                "items": [{"ingredient": "Packaging", "quantity": 300, "unit_price": 7.5, "line_total": 2250.0}],
            },
            requested_by_agent=AgentName.PROCUREMENT.value,
            status=ApprovalStatus.PENDING.value,
        )
    )
    db.flush()

    # ---- inventory ledger for the last 7 days ------------------------------
    ledger_days = [today - timedelta(days=offset) for offset in range(6, 0, -1)]
    purchase_by_day: Dict[date, Dict[int, float]] = {}
    received_day = today - timedelta(days=6)
    purchase_by_day[received_day] = {
        ingredients[name].id: qty for name, qty, _ in received_items
    }
    waste_plan = [
        (today - timedelta(days=5), "Lettuce", 0.4, "Trim waste after lunch service"),
        (today - timedelta(days=3), "Lettuce", 0.3, "Wilted leaves discarded"),
        (today - timedelta(days=1), "Eggs", 4, "Broken during handling"),
        (today - timedelta(days=1), "Milk", 0.5, "Expired carton discarded"),
    ]
    consumption_window = {ingredient.id: 0.0 for ingredient in ingredients.values()}
    for day in ledger_days:
        for ingredient_id, qty in consumption_by_day.get(day, {}).items():
            consumption_window[ingredient_id] = consumption_window.get(ingredient_id, 0) + qty
    purchases_window: Dict[int, float] = {}
    for day_map in purchase_by_day.values():
        for ingredient_id, qty in day_map.items():
            purchases_window[ingredient_id] = purchases_window.get(ingredient_id, 0) + qty
    waste_window: Dict[int, float] = {}
    for _, name, qty, _ in waste_plan:
        waste_window[ingredients[name].id] = waste_window.get(ingredients[name].id, 0) + qty

    running = {
        ingredient.id: round(
            ingredient.current_stock
            + consumption_window.get(ingredient.id, 0.0)
            - purchases_window.get(ingredient.id, 0.0)
            + waste_window.get(ingredient.id, 0.0),
            4,
        )
        for ingredient in ingredients.values()
    }

    for day in ledger_days:
        stamp = datetime.combine(day, time(20, 30))
        for ingredient_id, qty in purchase_by_day.get(day, {}).items():
            ingredient = db.get(Ingredient, ingredient_id)
            running[ingredient_id] = round(running[ingredient_id] + qty, 4)
            db.add(
                InventoryMovement(
                    ingredient_id=ingredient_id,
                    movement_type="purchase",
                    quantity=round(qty, 4),
                    unit_cost=ingredient.cost_per_unit,
                    stock_after=running[ingredient_id],
                    reason=f"Received {received_po.po_number}",
                    reference_type="purchase_order",
                    reference_id=received_po.id,
                    created_at=datetime.combine(day, time(9, 30)),
                )
            )
        for waste_day, name, qty, reason in waste_plan:
            if waste_day != day:
                continue
            ingredient = ingredients[name]
            running[ingredient.id] = round(running[ingredient.id] - qty, 4)
            db.add(
                InventoryMovement(
                    ingredient_id=ingredient.id,
                    movement_type="waste",
                    quantity=-qty,
                    unit_cost=ingredient.cost_per_unit,
                    stock_after=max(running[ingredient.id], 0.0),
                    reason=reason,
                    reference_type="waste_log",
                    created_at=datetime.combine(waste_day, time(15, 0)),
                )
            )
        for ingredient_id, qty in consumption_by_day.get(day, {}).items():
            if qty <= 0:
                continue
            ingredient = db.get(Ingredient, ingredient_id)
            running[ingredient_id] = round(running[ingredient_id] - qty, 4)
            db.add(
                InventoryMovement(
                    ingredient_id=ingredient_id,
                    movement_type="sale",
                    quantity=-round(qty, 4),
                    unit_cost=ingredient.cost_per_unit,
                    stock_after=max(running[ingredient_id], 0.0),
                    reason="Daily sales consumption",
                    reference_type="sales_day",
                    reference_id=int(day.strftime("%y%m%d")),
                    created_at=stamp,
                )
            )
    db.flush()

    # ---- expenses ----------------------------------------------------------
    expense_categories = ["Utilities", "Salaries", "Rent", "Supplies", "Maintenance", "Marketing"]
    for offset in range(45, 0, -1):
        day = today - timedelta(days=offset)
        db.add(
            Expense(
                category="Utilities",
                description="Electricity and gas",
                amount=round(RNG.uniform(550, 950), 2),
                expense_date=day,
                created_by=users["manager"].id,
            )
        )
        if offset % 7 == 0:
            db.add(
                Expense(
                    category="Salaries",
                    description="Weekly kitchen and counter wages",
                    amount=round(RNG.uniform(28000, 32000), 2),
                    expense_date=day,
                    created_by=users["manager"].id,
                )
            )
        if offset % 30 == 0:
            db.add(
                Expense(
                    category="Rent",
                    description="Monthly canteen space rent",
                    amount=85000,
                    expense_date=day,
                    created_by=users["manager"].id,
                )
            )
        if RNG.random() < 0.35:
            db.add(
                Expense(
                    category=RNG.choice(["Supplies", "Maintenance", "Marketing"]),
                    description=RNG.choice(["Cleaning supplies", "Fryer servicing", "Poster printing", "Utensil replacement"]),
                    amount=round(RNG.uniform(350, 1800), 2),
                    expense_date=day,
                    created_by=users["manager"].id,
                )
            )
    db.add(
        Expense(
            category="Utilities",
            description="Projected electricity for next month (AI estimate)",
            amount=24500.0,
            expense_date=today,
            created_by=users["manager"].id,
            is_estimate=True,
            notes="Estimated from the last three months; not a recorded transaction.",
        )
    )

    # ---- customer feedback -------------------------------------------------
    feedback_candidates = [order for order in sales_by_day.get(today - timedelta(days=1), []) if order.status == "completed"][:8]
    comments = {
        5: ["Loved the chicken roll!", "Fast service, fresh fries.", "Best tea on campus."],
        4: ["Good food, slightly long wait.", "Biryani was nice today."],
        3: ["Table was not clean.", "Fries were a bit cold."],
        2: ["Order took too long.", "Burger was undercooked."],
    }
    for order in feedback_candidates:
        rating = RNG.choices([5, 4, 3, 2], weights=[5, 3, 1, 1])[0]
        comment = RNG.choice(comments.get(rating, [""]))
        sentiment = "positive" if rating >= 4 else "negative" if rating <= 2 else "neutral"
        db.add(
            CustomerFeedback(
                customer_id=order.customer_id,
                order_id=order.id,
                rating=rating,
                comment=comment,
                sentiment=sentiment,
                created_at=order.completed_at or order.created_at,
            )
        )

    # ---- settings ----------------------------------------------------------
    defaults = {
        "business_name": "Campus Bites Canteen",
        "business_type": "University canteen",
        "currency": "PKR",
        "timezone": "Asia/Karachi",
        "opening_hours": "08:00 - 20:00",
        "address": "Student Centre, Block C, University Campus",
        "phone": "+92 300 0000000",
        "ai_auto_forecast": "true",
    }
    for key, value in defaults.items():
        db.add(BusinessSetting(key=key, value=value))

    # ---- forecasts ---------------------------------------------------------
    db.flush()
    forecasting.generate_forecasts(db, days_ahead=3)
    db.flush()

    # ---- agent activity & workflow history ---------------------------------
    now_t = datetime.utcnow()
    yesterday = now_t - timedelta(days=1)
    waste_exec = WorkflowExecution(
        workflow_name="waste_prevention",
        trigger="schedule",
        status=WorkflowStatus.COMPLETED.value,
        started_at=yesterday.replace(hour=18, minute=5, second=0, microsecond=0),
        finished_at=yesterday.replace(hour=18, minute=6, second=0, microsecond=0),
        state={
            "stage": "completed",
            "summary": "Waste prevention review: flagged slow-moving drinks and lettuce spoilage risk.",
        },
        created_by=users["manager"].id,
    )
    db.add(waste_exec)
    db.flush()

    activity_specs = [
        (AgentName.OPERATIONS.value, "summary", "Daily operational briefing generated.", now_t - timedelta(hours=6), None),
        (AgentName.DEMAND.value, "decision", "Forecast complete: Chicken Roll and Biryani lead tomorrow's demand.", now_t - timedelta(hours=5, minutes=40), None),
        (AgentName.INVENTORY.value, "alert", "Chicken stock is below the reorder point (9 kg vs 18 kg minimum).", now_t - timedelta(hours=4, minutes=5), "get_inventory_status"),
        (AgentName.PROCUREMENT.value, "decision", "Compared 4 suppliers for chicken; FreshFarm Supplies ranked first on cost and lead time.", now_t - timedelta(hours=3, minutes=50), "compare_suppliers"),
        (AgentName.PROCUREMENT.value, "action", f"Created purchase order {pending_po.po_number} for Prime Foods Co; awaiting owner approval.", now_t - timedelta(hours=3, minutes=30), "create_purchase_order"),
        (AgentName.OPERATIONS.value, "summary", "Approval request raised for packaging stock.", now_t - timedelta(hours=3, minutes=28), None),
        (AgentName.DEMAND.value, "analysis", "Sales velocity for tea and coffee softened this week; prep reduction suggested.", yesterday.replace(hour=18, minute=5, second=0, microsecond=0), "get_product_sales"),
        (AgentName.INVENTORY.value, "alert", "Lettuce expires in 2 days with 2.5 kg remaining.", yesterday.replace(hour=18, minute=5, second=10, microsecond=0), "get_expiring_ingredients"),
    ]
    for agent, event_type, message, created_at, tool in activity_specs:
        db.add(
            AgentActivity(
                agent=agent,
                event_type=event_type,
                message=message,
                status="warning" if event_type == "alert" else "success",
                tool_name=tool,
                workflow_id=waste_exec.id if created_at == yesterday.replace(hour=18, minute=5, second=0, microsecond=0) else None,
                created_at=created_at,
            )
        )

    # ---- recommendations ---------------------------------------------------
    db.flush()
    insights.analyze_inventory(db)
    insights.analyze_expiry(db)
    insights.analyze_slow_movers(db)
    insights.analyze_supplier_pricing(db)
    insights.analyze_demand(db)

    # ---- notifications -----------------------------------------------------
    for role_name in ("admin", "manager"):
        user = users[role_name]
        db.add(
            Notification(
                user_id=user.id,
                title="Purchase approval required",
                message=f"{pending_po.po_number} from Prime Foods Co (2250) is waiting for approval.",
                severity="warning",
                link="/dashboard#/procurement",
            )
        )
        db.add(
            Notification(
                user_id=user.id,
                title="Chicken stock below reorder point",
                message="Chicken is at 9 kg against an 18 kg safety threshold.",
                severity="critical",
                link="/dashboard#/inventory",
            )
        )
    for record in waste_plan[:2]:
        db.add(
            Notification(
                user_id=users["manager"].id,
                title="Waste recorded",
                message=f"{record[2]:g} {record[1]} recorded as waste: {record[3]}.",
                severity="info",
                link="/dashboard#/inventory",
            )
        )

    db.add(
        AuditLog(
            user_id=users["admin"].id,
            user_email="admin@bizpilot.app",
            action="demo.seeded",
            entity="system",
            detail="Demo dataset generated",
        )
    )
    db.commit()

    return {
        "users": 4,
        "products": len(products),
        "ingredients": len(ingredients),
        "orders": orders_created,
        "order_items": item_count,
        "suppliers": len(suppliers),
        "purchase_orders": 3,
        "forecasts": db.query(DemandForecast).count(),
        "recommendations": db.query(AIRecommendation).count(),
    }


def seed_if_empty() -> bool:
    import app.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(User).count() > 0:
            return False
        seed_all(db)
        return True
    finally:
        db.close()


def reset_demo_data() -> dict:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        summary = seed_all(db)
        return {"seeded": summary}
    finally:
        db.close()


if __name__ == "__main__":
    summary = reset_demo_data()
    print("BizPilot demo data seeded:", summary)
