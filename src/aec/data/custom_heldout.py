# ruff: noqa: E501
import sqlite3
from pathlib import Path

from aec.models import Task

SCHEMA_SQL = """
CREATE TABLE warehouses (
    warehouse_id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    region TEXT NOT NULL,
    capacity_units INTEGER NOT NULL,
    active INTEGER NOT NULL
);
CREATE TABLE suppliers (
    supplier_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL,
    rating REAL NOT NULL
);
CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL,
    unit_cost REAL NOT NULL,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(supplier_id)
);
CREATE TABLE inventory (
    warehouse_id INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    qty_on_hand INTEGER NOT NULL,
    reorder_point INTEGER NOT NULL,
    PRIMARY KEY (warehouse_id, product_id)
);
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    segment TEXT NOT NULL,
    region TEXT NOT NULL,
    signup_year INTEGER NOT NULL
);
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    warehouse_id INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL,
    discount_pct REAL NOT NULL
);
CREATE TABLE order_items (
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    qty INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    PRIMARY KEY (order_id, product_id)
);
CREATE TABLE shipments (
    shipment_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    carrier TEXT NOT NULL,
    ship_date TEXT NOT NULL,
    delivery_days INTEGER,
    shipping_cost REAL NOT NULL
);
""".strip()


def build_heldout_db(db_dir: Path) -> Path:
    """Create the deterministic logistics SQLite database for the custom held-out set."""
    db_path = db_dir / "logistics_heldout" / "logistics_heldout.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            "INSERT INTO warehouses VALUES (?, ?, ?, ?, ?);",
            [
                (1, "WH-NA-1", "North America", 10000, 1),
                (2, "WH-EU-1", "Europe", 8000, 1),
                (3, "WH-AP-1", "APAC", 6000, 1),
                (4, "WH-NA-2", "North America", 4500, 0),
                (5, "WH-EU-2", "Europe", 7500, 1),
            ],
        )
        conn.executemany(
            "INSERT INTO suppliers VALUES (?, ?, ?, ?, ?);",
            [
                (1, "Nordic Parts", "Sweden", 7, 4.8),
                (2, "Pacific Micro", "Japan", 12, 4.5),
                (3, "Apex Metals", "USA", 4, 4.2),
                (4, "Rhine Sensors", "Germany", 6, 4.9),
                (5, "Andes Packaging", "Chile", 15, 3.7),
                (6, "Solstice Optics", "USA", 5, 4.6),
            ],
        )
        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?);",
            [
                (1, "SKU-101", "Thermal Sensor", "Electronics", 120.0, 70.0, 4),
                (2, "SKU-102", "Micro Servo", "Electronics", 85.0, 45.0, 2),
                (3, "SKU-103", "Steel Bracket", "Hardware", 18.0, 8.0, 3),
                (4, "SKU-104", "Optical Lens", "Optics", 240.0, 130.0, 6),
                (5, "SKU-105", "Foam Insert", "Packaging", 6.0, 2.5, 5),
                (6, "SKU-106", "Torque Bolt", "Hardware", 12.0, 4.0, 1),
                (7, "SKU-107", "Pressure Valve", "Hardware", 95.0, 50.0, 1),
                (8, "SKU-108", "LiDAR Module", "Optics", 520.0, 310.0, 6),
                (9, "SKU-109", "Control Board", "Electronics", 190.0, 105.0, 2),
                (10, "SKU-110", "Crate Liner", "Packaging", 14.0, 5.0, 5),
            ],
        )
        conn.executemany(
            "INSERT INTO inventory VALUES (?, ?, ?, ?);",
            [
                (1, 1, 150, 50),
                (1, 2, 40, 60),
                (1, 3, 500, 100),
                (1, 4, 25, 30),
                (1, 5, 1200, 300),
                (1, 8, 8, 15),
                (2, 1, 80, 40),
                (2, 6, 400, 120),
                (2, 7, 30, 50),
                (2, 9, 65, 40),
                (3, 2, 110, 50),
                (3, 5, 900, 200),
                (3, 8, 5, 10),
                (3, 9, 45, 50),
                (4, 3, 200, 50),
                (5, 4, 55, 25),
                (5, 7, 90, 40),
                (5, 10, 350, 150),
            ],
        )
        conn.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?);",
            [
                (1, "Helios Robotics", "Enterprise", "North America", 2022),
                (2, "Vanguard Aero", "Enterprise", "Europe", 2021),
                (3, "Kanto Labs", "Midmarket", "APAC", 2023),
                (4, "Boreal Med", "Midmarket", "Europe", 2022),
                (5, "Mesa Farms", "SMB", "North America", 2024),
                (6, "Delta Marine", "Enterprise", "North America", 2021),
                (7, "Osaka Precision", "Midmarket", "APAC", 2023),
                (8, "Alpine Drones", "SMB", "Europe", 2024),
            ],
        )
        conn.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?);",
            [
                (101, 1, 1, "2025-01-10", "delivered", 0.05),
                (102, 2, 2, "2025-01-14", "delivered", 0.10),
                (103, 3, 3, "2025-01-20", "shipped", 0.00),
                (104, 1, 1, "2025-02-02", "delivered", 0.05),
                (105, 4, 2, "2025-02-11", "cancelled", 0.00),
                (106, 5, 1, "2025-02-18", "delivered", 0.00),
                (107, 6, 1, "2025-03-01", "delivered", 0.15),
                (108, 2, 5, "2025-03-09", "delivered", 0.10),
                (109, 7, 3, "2025-03-15", "pending", 0.00),
                (110, 6, 2, "2025-03-22", "delivered", 0.10),
                (111, 3, 3, "2025-04-04", "delivered", 0.05),
                (112, 8, 5, "2025-04-12", "shipped", 0.00),
                (113, 4, 2, "2025-04-19", "delivered", 0.05),
                (114, 1, 1, "2025-05-03", "delivered", 0.10),
            ],
        )
        conn.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?, ?);",
            [
                (101, 1, 10, 120.0),
                (101, 3, 50, 18.0),
                (102, 1, 8, 120.0),
                (102, 7, 12, 95.0),
                (103, 2, 20, 85.0),
                (103, 9, 5, 190.0),
                (104, 4, 6, 240.0),
                (104, 8, 2, 520.0),
                (105, 6, 100, 12.0),
                (106, 5, 200, 6.0),
                (107, 8, 4, 520.0),
                (107, 1, 15, 120.0),
                (108, 4, 10, 240.0),
                (108, 10, 80, 14.0),
                (109, 2, 15, 85.0),
                (110, 3, 120, 18.0),
                (110, 4, 5, 240.0),
                (111, 8, 3, 520.0),
                (111, 9, 10, 190.0),
                (112, 7, 8, 95.0),
                (113, 6, 60, 12.0),
                (113, 9, 6, 190.0),
                (114, 1, 20, 120.0),
                (114, 8, 5, 520.0),
            ],
        )
        conn.executemany(
            "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?);",
            [
                (1, 101, "FastFreight", "2025-01-11", 3, 45.0),
                (2, 102, "EuroPost", "2025-01-15", 5, 60.0),
                (3, 103, "SkyCargo", "2025-01-22", None, 110.0),
                (4, 104, "FastFreight", "2025-02-03", 2, 80.0),
                (5, 106, "GroundLine", "2025-02-19", 6, 25.0),
                (6, 107, "SkyCargo", "2025-03-02", 2, 150.0),
                (7, 108, "EuroPost", "2025-03-10", 4, 95.0),
                (8, 110, "FastFreight", "2025-03-23", 4, 70.0),
                (9, 111, "SkyCargo", "2025-04-05", 3, 130.0),
                (10, 112, "EuroPost", "2025-04-13", None, 55.0),
                (11, 113, "EuroPost", "2025-04-20", 5, 65.0),
                (12, 114, "FastFreight", "2025-05-04", 2, 120.0),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


# 108 hand-written SQL tasks: 27 easy, 27 medium, 27 hard, 27 extra.
_HELDOUT_SPECS: list[tuple[str, str, str]] = [
    # --- EASY (27): single-table filters, projections, basic aggregates, ordering ---
    ("easy", "List all active warehouse codes.", "SELECT code FROM warehouses WHERE active = 1"),
    (
        "easy",
        "How many warehouses are in Europe?",
        "SELECT COUNT(*) FROM warehouses WHERE region = 'Europe'",
    ),
    (
        "easy",
        "Return the names of all suppliers in the USA.",
        "SELECT name FROM suppliers WHERE country = 'USA'",
    ),
    ("easy", "What is the highest supplier rating?", "SELECT MAX(rating) FROM suppliers"),
    (
        "easy",
        "List product names in the Electronics category.",
        "SELECT name FROM products WHERE category = 'Electronics'",
    ),
    (
        "easy",
        "How many distinct product categories exist?",
        "SELECT COUNT(DISTINCT category) FROM products",
    ),
    (
        "easy",
        "List SKUs of products priced above 100.",
        "SELECT sku FROM products WHERE unit_price > 100",
    ),
    (
        "easy",
        "What is the average unit cost across all products?",
        "SELECT AVG(unit_cost) FROM products",
    ),
    (
        "easy",
        "List customer names in the Enterprise segment.",
        "SELECT name FROM customers WHERE segment = 'Enterprise'",
    ),
    (
        "easy",
        "How many customers signed up in 2024?",
        "SELECT COUNT(*) FROM customers WHERE signup_year = 2024",
    ),
    (
        "easy",
        "Return order IDs with status 'delivered'.",
        "SELECT order_id FROM orders WHERE status = 'delivered'",
    ),
    (
        "easy",
        "How many orders were cancelled?",
        "SELECT COUNT(*) FROM orders WHERE status = 'cancelled'",
    ),
    (
        "easy",
        "List order IDs that received a discount of at least 10%.",
        "SELECT order_id FROM orders WHERE discount_pct >= 0.10",
    ),
    (
        "easy",
        "What is the total quantity on hand across all inventory rows?",
        "SELECT SUM(qty_on_hand) FROM inventory",
    ),
    ("easy", "List distinct carrier names in shipments.", "SELECT DISTINCT carrier FROM shipments"),
    (
        "easy",
        "How many shipments have not been delivered yet (delivery_days is NULL)?",
        "SELECT COUNT(*) FROM shipments WHERE delivery_days IS NULL",
    ),
    ("easy", "What is the minimum shipping cost?", "SELECT MIN(shipping_cost) FROM shipments"),
    (
        "easy",
        "List warehouse codes ordered by capacity descending.",
        "SELECT code FROM warehouses ORDER BY capacity_units DESC",
    ),
    (
        "easy",
        "Return the top 3 most expensive product names.",
        "SELECT name FROM products ORDER BY unit_price DESC LIMIT 3",
    ),
    (
        "easy",
        "List supplier names with lead time under 7 days.",
        "SELECT name FROM suppliers WHERE lead_time_days < 7",
    ),
    (
        "easy",
        "How many orders were placed in March 2025?",
        "SELECT COUNT(*) FROM orders WHERE order_date LIKE '2025-03-%'",
    ),
    (
        "easy",
        "List customer names in APAC ordered alphabetically.",
        "SELECT name FROM customers WHERE region = 'APAC' ORDER BY name ASC",
    ),
    (
        "easy",
        "What is the total shipping cost for SkyCargo?",
        "SELECT SUM(shipping_cost) FROM shipments WHERE carrier = 'SkyCargo'",
    ),
    (
        "easy",
        "List product IDs where qty_on_hand is below reorder_point.",
        "SELECT DISTINCT product_id FROM inventory WHERE qty_on_hand < reorder_point",
    ),
    (
        "easy",
        "What is the total capacity of active warehouses?",
        "SELECT SUM(capacity_units) FROM warehouses WHERE active = 1",
    ),
    (
        "easy",
        "Return the SKU and name of the cheapest product.",
        "SELECT sku, name FROM products ORDER BY unit_price ASC LIMIT 1",
    ),
    (
        "easy",
        "How many order line items have quantity greater than 50?",
        "SELECT COUNT(*) FROM order_items WHERE qty > 50",
    ),
    # --- MEDIUM (27): 2-table joins, GROUP BY, basic HAVING, computed columns ---
    (
        "medium",
        "Count products per category.",
        "SELECT category, COUNT(*) FROM products GROUP BY category",
    ),
    (
        "medium",
        "Average unit price per product category.",
        "SELECT category, AVG(unit_price) FROM products GROUP BY category",
    ),
    (
        "medium",
        "List each product name with its supplier name.",
        "SELECT p.name, s.name FROM products p JOIN suppliers s ON p.supplier_id = s.supplier_id",
    ),
    (
        "medium",
        "Count how many products each supplier provides.",
        "SELECT s.name, COUNT(p.product_id) FROM suppliers s LEFT JOIN products p ON s.supplier_id = p.supplier_id GROUP BY s.supplier_id, s.name",
    ),
    (
        "medium",
        "Total quantity on hand per warehouse code.",
        "SELECT w.code, SUM(i.qty_on_hand) FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id GROUP BY w.warehouse_id, w.code",
    ),
    (
        "medium",
        "List product names stocked in warehouse WH-NA-1.",
        "SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id JOIN warehouses w ON i.warehouse_id = w.warehouse_id WHERE w.code = 'WH-NA-1'",
    ),
    (
        "medium",
        "Count orders per customer name.",
        "SELECT c.name, COUNT(o.order_id) FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.customer_id, c.name",
    ),
    (
        "medium",
        "Average delivery days per carrier for delivered shipments.",
        "SELECT carrier, AVG(delivery_days) FROM shipments WHERE delivery_days IS NOT NULL GROUP BY carrier",
    ),
    (
        "medium",
        "List order IDs and their gross line total (SUM(qty * unit_price)).",
        "SELECT order_id, SUM(qty * unit_price) FROM order_items GROUP BY order_id",
    ),
    (
        "medium",
        "List customer names who placed at least 2 orders.",
        "SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.customer_id, c.name HAVING COUNT(o.order_id) >= 2",
    ),
    (
        "medium",
        "Find product categories whose average unit price exceeds 100.",
        "SELECT category FROM products GROUP BY category HAVING AVG(unit_price) > 100",
    ),
    (
        "medium",
        "Total shipping cost per warehouse code.",
        "SELECT w.code, SUM(sh.shipping_cost) FROM warehouses w JOIN orders o ON w.warehouse_id = o.warehouse_id JOIN shipments sh ON o.order_id = sh.order_id GROUP BY w.warehouse_id, w.code",
    ),
    (
        "medium",
        "List order IDs and customer names for orders shipped by SkyCargo.",
        "SELECT o.order_id, c.name FROM orders o JOIN customers c ON o.customer_id = c.customer_id JOIN shipments sh ON o.order_id = sh.order_id WHERE sh.carrier = 'SkyCargo'",
    ),
    (
        "medium",
        "Unit gross margin (unit_price - unit_cost) for each product name.",
        "SELECT name, unit_price - unit_cost FROM products",
    ),
    (
        "medium",
        "Total ordered quantity per product name.",
        "SELECT p.name, SUM(oi.qty) FROM products p JOIN order_items oi ON p.product_id = oi.product_id GROUP BY p.product_id, p.name",
    ),
    ("medium", "Count orders by status.", "SELECT status, COUNT(*) FROM orders GROUP BY status"),
    (
        "medium",
        "List warehouse codes that have at least one product below reorder_point.",
        "SELECT DISTINCT w.code FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id WHERE i.qty_on_hand < i.reorder_point",
    ),
    (
        "medium",
        "Total inventory value (qty_on_hand * unit_cost) per warehouse code.",
        "SELECT w.code, SUM(i.qty_on_hand * p.unit_cost) FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id JOIN products p ON i.product_id = p.product_id GROUP BY w.warehouse_id, w.code",
    ),
    (
        "medium",
        "List customer regions and the count of delivered orders per region.",
        "SELECT c.region, COUNT(o.order_id) FROM customers c JOIN orders o ON c.customer_id = o.customer_id WHERE o.status = 'delivered' GROUP BY c.region",
    ),
    (
        "medium",
        "Find suppliers whose products average more than 100 in unit_price.",
        "SELECT s.name FROM suppliers s JOIN products p ON s.supplier_id = p.supplier_id GROUP BY s.supplier_id, s.name HAVING AVG(p.unit_price) > 100",
    ),
    (
        "medium",
        "List orders that have no shipment record yet.",
        "SELECT o.order_id FROM orders o LEFT JOIN shipments sh ON o.order_id = sh.order_id WHERE sh.shipment_id IS NULL",
    ),
    (
        "medium",
        "Count distinct products ordered per customer segment.",
        "SELECT c.segment, COUNT(DISTINCT oi.product_id) FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id GROUP BY c.segment",
    ),
    (
        "medium",
        "List carriers with average shipping cost over 80.",
        "SELECT carrier FROM shipments GROUP BY carrier HAVING AVG(shipping_cost) > 80",
    ),
    (
        "medium",
        "Total gross revenue (qty * unit_price) per product category.",
        "SELECT p.category, SUM(oi.qty * oi.unit_price) FROM products p JOIN order_items oi ON p.product_id = oi.product_id GROUP BY p.category",
    ),
    (
        "medium",
        "List warehouse regions and count of active warehouses in each.",
        "SELECT region, COUNT(*) FROM warehouses WHERE active = 1 GROUP BY region",
    ),
    (
        "medium",
        "Find products with total stock across all warehouses under 100 units.",
        "SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id GROUP BY p.product_id, p.name HAVING SUM(i.qty_on_hand) < 100",
    ),
    (
        "medium",
        "List order IDs and ship dates for customer Helios Robotics.",
        "SELECT o.order_id, sh.ship_date FROM orders o JOIN customers c ON o.customer_id = c.customer_id JOIN shipments sh ON o.order_id = sh.order_id WHERE c.name = 'Helios Robotics'",
    ),
    # --- HARD (27): multi-table joins, net revenue with discounts, subqueries, set ops ---
    (
        "hard",
        "Net revenue (after discount_pct) per delivered order ID.",
        "SELECT o.order_id, SUM(oi.qty * oi.unit_price) * (1.0 - o.discount_pct) FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.order_id, o.discount_pct",
    ),
    (
        "hard",
        "List customers whose total gross spend across delivered orders exceeds 4000.",
        "SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY c.customer_id, c.name HAVING SUM(oi.qty * oi.unit_price) > 4000",
    ),
    (
        "hard",
        "Find products stocked in WH-NA-1 but not in WH-EU-1.",
        "SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id JOIN warehouses w ON i.warehouse_id = w.warehouse_id WHERE w.code = 'WH-NA-1' EXCEPT SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id JOIN warehouses w ON i.warehouse_id = w.warehouse_id WHERE w.code = 'WH-EU-1'",
    ),
    (
        "hard",
        "Find product names stocked in both WH-NA-1 and WH-AP-1.",
        "SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id JOIN warehouses w ON i.warehouse_id = w.warehouse_id WHERE w.code = 'WH-NA-1' INTERSECT SELECT p.name FROM products p JOIN inventory i ON p.product_id = i.product_id JOIN warehouses w ON i.warehouse_id = w.warehouse_id WHERE w.code = 'WH-AP-1'",
    ),
    (
        "hard",
        "List products whose unit_price is above the average unit_price of their own category.",
        "SELECT p.name FROM products p WHERE p.unit_price > (SELECT AVG(p2.unit_price) FROM products p2 WHERE p2.category = p.category)",
    ),
    (
        "hard",
        "Find the supplier name with the highest total gross revenue from delivered orders.",
        "SELECT s.name FROM suppliers s JOIN products p ON s.supplier_id = p.supplier_id JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY s.supplier_id, s.name ORDER BY SUM(oi.qty * oi.unit_price) DESC LIMIT 1",
    ),
    (
        "hard",
        "Total net profit (discounted revenue minus unit_cost * qty) per product category for delivered orders.",
        "SELECT p.category, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost)) FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY p.category",
    ),
    (
        "hard",
        "List customers who ordered Optics products and also ordered Electronics products.",
        "SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id WHERE p.category = 'Optics' INTERSECT SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id WHERE p.category = 'Electronics'",
    ),
    (
        "hard",
        "List warehouse codes that fulfilled zero orders.",
        "SELECT code FROM warehouses WHERE warehouse_id NOT IN (SELECT DISTINCT warehouse_id FROM orders)",
    ),
    (
        "hard",
        "Find orders whose gross value exceeds the average gross value of all orders.",
        "WITH totals AS (SELECT order_id, SUM(qty * unit_price) AS gross FROM order_items GROUP BY order_id) SELECT order_id FROM totals WHERE gross > (SELECT AVG(gross) FROM totals)",
    ),
    (
        "hard",
        "Monthly delivered order count (YYYY-MM) ordered chronologically.",
        "SELECT substr(order_date, 1, 7) AS ym, COUNT(*) FROM orders WHERE status = 'delivered' GROUP BY ym ORDER BY ym ASC",
    ),
    (
        "hard",
        "List customer segments with total net revenue from delivered orders.",
        "SELECT c.segment, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY c.segment",
    ),
    (
        "hard",
        "Find carriers that shipped orders for at least 3 distinct customers.",
        "SELECT sh.carrier FROM shipments sh JOIN orders o ON sh.order_id = o.order_id GROUP BY sh.carrier HAVING COUNT(DISTINCT o.customer_id) >= 3",
    ),
    (
        "hard",
        "List products that have never appeared in a delivered order.",
        "SELECT name FROM products WHERE product_id NOT IN (SELECT DISTINCT oi.product_id FROM order_items oi JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered')",
    ),
    (
        "hard",
        "Average shipping cost as a percentage of gross order value for shipped/delivered orders.",
        "WITH g AS (SELECT order_id, SUM(qty * unit_price) AS gross FROM order_items GROUP BY order_id) SELECT AVG(sh.shipping_cost / g.gross * 100.0) FROM shipments sh JOIN g ON sh.order_id = g.order_id",
    ),
    (
        "hard",
        "List orders fulfilled from a warehouse in a different region than the customer.",
        "SELECT o.order_id FROM orders o JOIN customers c ON o.customer_id = c.customer_id JOIN warehouses w ON o.warehouse_id = w.warehouse_id WHERE c.region != w.region",
    ),
    (
        "hard",
        "Find the warehouse code with the most distinct SKUs below reorder_point.",
        "SELECT w.code FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id WHERE i.qty_on_hand < i.reorder_point GROUP BY w.warehouse_id, w.code ORDER BY COUNT(*) DESC, w.code ASC LIMIT 1",
    ),
    (
        "hard",
        "List suppliers whose products are all priced below 100.",
        "SELECT s.name FROM suppliers s WHERE NOT EXISTS (SELECT 1 FROM products p WHERE p.supplier_id = s.supplier_id AND p.unit_price >= 100)",
    ),
    (
        "hard",
        "Total units sold per supplier country for delivered orders.",
        "SELECT s.country, SUM(oi.qty) FROM suppliers s JOIN products p ON s.supplier_id = p.supplier_id JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY s.country",
    ),
    (
        "hard",
        "List orders that contain more than 1 distinct product category.",
        "SELECT oi.order_id FROM order_items oi JOIN products p ON oi.product_id = p.product_id GROUP BY oi.order_id HAVING COUNT(DISTINCT p.category) > 1",
    ),
    (
        "hard",
        "Find the customer who paid the highest total shipping cost.",
        "SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN shipments sh ON o.order_id = sh.order_id GROUP BY c.customer_id, c.name ORDER BY SUM(sh.shipping_cost) DESC LIMIT 1",
    ),
    (
        "hard",
        "For each active warehouse, compute utilization ratio: SUM(qty_on_hand) * 1.0 / capacity_units.",
        "SELECT w.code, SUM(i.qty_on_hand) * 1.0 / w.capacity_units FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id WHERE w.active = 1 GROUP BY w.warehouse_id, w.code, w.capacity_units",
    ),
    (
        "hard",
        "List product names whose ordered quantity in delivered orders exceeds their total qty_on_hand.",
        "WITH sold AS (SELECT oi.product_id, SUM(oi.qty) AS q_sold FROM order_items oi JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY oi.product_id), stock AS (SELECT product_id, SUM(qty_on_hand) AS q_stock FROM inventory GROUP BY product_id) SELECT p.name FROM products p JOIN sold ON p.product_id = sold.product_id JOIN stock ON p.product_id = stock.product_id WHERE sold.q_sold > stock.q_stock",
    ),
    (
        "hard",
        "List delivered orders whose delivery_days was strictly less than the carrier's average delivery_days.",
        "SELECT sh.order_id FROM shipments sh WHERE sh.delivery_days IS NOT NULL AND sh.delivery_days < (SELECT AVG(sh2.delivery_days) FROM shipments sh2 WHERE sh2.carrier = sh.carrier AND sh2.delivery_days IS NOT NULL)",
    ),
    (
        "hard",
        "Count orders per warehouse region excluding cancelled orders.",
        "SELECT w.region, COUNT(o.order_id) FROM warehouses w JOIN orders o ON w.warehouse_id = o.warehouse_id WHERE o.status != 'cancelled' GROUP BY w.region",
    ),
    (
        "hard",
        "List customers who placed delivered orders in at least 2 different months.",
        "SELECT c.name FROM customers c JOIN orders o ON c.customer_id = o.customer_id WHERE o.status = 'delivered' GROUP BY c.customer_id, c.name HAVING COUNT(DISTINCT substr(o.order_date, 1, 7)) >= 2",
    ),
    (
        "hard",
        "Find the category with the highest average gross margin ratio ((unit_price - unit_cost) / unit_price).",
        "SELECT category FROM products GROUP BY category ORDER BY AVG((unit_price - unit_cost) / unit_price) DESC LIMIT 1",
    ),
    # --- EXTRA (27): window functions, multi-CTE pipelines, ranking, running totals ---
    (
        "extra",
        "Rank products by unit_price descending within each category using DENSE_RANK.",
        "SELECT category, name, DENSE_RANK() OVER (PARTITION BY category ORDER BY unit_price DESC) AS rnk FROM products ORDER BY category, rnk, name",
    ),
    (
        "extra",
        "Return the single highest-revenue delivered order per customer using ROW_NUMBER.",
        "WITH ord_rev AS (SELECT o.customer_id, o.order_id, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS net_rev FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.customer_id, o.order_id, o.discount_pct), ranked AS (SELECT customer_id, order_id, net_rev, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY net_rev DESC, order_id ASC) AS rn FROM ord_rev) SELECT c.name, r.order_id FROM ranked r JOIN customers c ON r.customer_id = c.customer_id WHERE r.rn = 1 ORDER BY c.name",
    ),
    (
        "extra",
        "Compute running cumulative delivered net revenue by order_date.",
        "WITH daily AS (SELECT o.order_date, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS net_rev FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.order_date) SELECT order_date, SUM(net_rev) OVER (ORDER BY order_date) AS cum_rev FROM daily ORDER BY order_date",
    ),
    (
        "extra",
        "For each customer with delivered orders, compute their share of total delivered net revenue.",
        "WITH cust_rev AS (SELECT c.name, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS rev FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY c.customer_id, c.name) SELECT name, rev / SUM(rev) OVER () AS share FROM cust_rev ORDER BY share DESC, name",
    ),
    (
        "extra",
        "Find the top-stocked product name in each active warehouse using window ranking.",
        "WITH ranked AS (SELECT w.code, p.name, i.qty_on_hand, ROW_NUMBER() OVER (PARTITION BY w.warehouse_id ORDER BY i.qty_on_hand DESC, p.name ASC) AS rn FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id JOIN products p ON i.product_id = p.product_id WHERE w.active = 1) SELECT code, name FROM ranked WHERE rn = 1 ORDER BY code",
    ),
    (
        "extra",
        "For each delivered order, show the difference between its gross total and the previous delivered order's gross total using LAG.",
        "WITH g AS (SELECT o.order_id, o.order_date, SUM(oi.qty * oi.unit_price) AS gross FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.order_id, o.order_date) SELECT order_id, gross - LAG(gross) OVER (ORDER BY order_date, order_id) AS delta FROM g ORDER BY order_date, order_id",
    ),
    (
        "extra",
        "List the top 2 suppliers by delivered net profit, including supplier name and profit.",
        "SELECT s.name, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost)) AS profit FROM suppliers s JOIN products p ON s.supplier_id = p.supplier_id JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY s.supplier_id, s.name ORDER BY profit DESC LIMIT 2",
    ),
    (
        "extra",
        "Compute month-over-month net revenue change for delivered orders using LAG.",
        "WITH m AS (SELECT substr(o.order_date, 1, 7) AS ym, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS rev FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY ym) SELECT ym, rev - LAG(rev) OVER (ORDER BY ym) AS mom_delta FROM m ORDER BY ym",
    ),
    (
        "extra",
        "Find warehouses whose total inventory cost exceeds the average inventory cost across all stocked warehouses.",
        "WITH wh_val AS (SELECT w.code, SUM(i.qty_on_hand * p.unit_cost) AS val FROM warehouses w JOIN inventory i ON w.warehouse_id = i.warehouse_id JOIN products p ON i.product_id = p.product_id GROUP BY w.warehouse_id, w.code) SELECT code FROM wh_val WHERE val > (SELECT AVG(val) FROM wh_val)",
    ),
    (
        "extra",
        "For each region, find the customer with the highest delivered net spend using RANK.",
        "WITH cr AS (SELECT c.region, c.name, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS spend FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY c.customer_id, c.region, c.name), rk AS (SELECT region, name, RANK() OVER (PARTITION BY region ORDER BY spend DESC) AS r FROM cr) SELECT region, name FROM rk WHERE r = 1 ORDER BY region, name",
    ),
    (
        "extra",
        "Compute net profit after subtracting shipping_cost per delivered order, ordered by net profit descending.",
        "WITH line_profit AS (SELECT o.order_id, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost)) AS gp FROM orders o JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id WHERE o.status = 'delivered' GROUP BY o.order_id) SELECT lp.order_id, lp.gp - sh.shipping_cost AS net_profit FROM line_profit lp JOIN shipments sh ON lp.order_id = sh.order_id ORDER BY net_profit DESC, lp.order_id ASC",
    ),
    (
        "extra",
        "List products that account for more than 15% of their category's delivered gross revenue.",
        "WITH pr AS (SELECT p.category, p.name, SUM(oi.qty * oi.unit_price) AS rev FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY p.product_id, p.category, p.name), sh AS (SELECT category, name, rev * 1.0 / SUM(rev) OVER (PARTITION BY category) AS pct FROM pr) SELECT name FROM sh WHERE pct > 0.15",
    ),
    (
        "extra",
        "Count how many delivered orders had shipping_cost below the carrier's median-proxy (average) shipping cost per carrier.",
        "WITH carrier_avg AS (SELECT carrier, AVG(shipping_cost) AS avg_c FROM shipments GROUP BY carrier) SELECT sh.carrier, COUNT(*) FROM shipments sh JOIN orders o ON sh.order_id = o.order_id JOIN carrier_avg ca ON sh.carrier = ca.carrier WHERE o.status = 'delivered' AND sh.shipping_cost < ca.avg_c GROUP BY sh.carrier",
    ),
    (
        "extra",
        "List customers whose average delivered order net value exceeds the overall average delivered order net value.",
        "WITH ord AS (SELECT o.order_id, o.customer_id, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS net_v FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.order_id, o.customer_id, o.discount_pct), cust AS (SELECT customer_id, AVG(net_v) AS avg_v FROM ord GROUP BY customer_id) SELECT c.name FROM customers c JOIN cust ON c.customer_id = cust.customer_id WHERE cust.avg_v > (SELECT AVG(net_v) FROM ord)",
    ),
    (
        "extra",
        "For each product category, compute the ratio of delivered net revenue to total inventory cost of that category.",
        "WITH rev AS (SELECT p.category, SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)) AS r FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY p.category), inv AS (SELECT p.category, SUM(i.qty_on_hand * p.unit_cost) AS c FROM products p JOIN inventory i ON p.product_id = i.product_id GROUP BY p.category) SELECT rev.category, rev.r / inv.c FROM rev JOIN inv ON rev.category = inv.category",
    ),
    (
        "extra",
        "Rank active warehouses by total delivered net revenue fulfilled, including warehouses with zero revenue.",
        "WITH wh_rev AS (SELECT w.code, COALESCE(SUM(oi.qty * oi.unit_price * (1.0 - o.discount_pct)), 0.0) AS rev FROM warehouses w LEFT JOIN orders o ON w.warehouse_id = o.warehouse_id AND o.status = 'delivered' LEFT JOIN order_items oi ON o.order_id = oi.order_id WHERE w.active = 1 GROUP BY w.warehouse_id, w.code) SELECT code, RANK() OVER (ORDER BY rev DESC) AS rnk FROM wh_rev ORDER BY rnk, code",
    ),
    (
        "extra",
        "List suppliers whose average lead time is lower than the global average and who have at least one product below reorder_point.",
        "SELECT DISTINCT s.name FROM suppliers s JOIN products p ON s.supplier_id = p.supplier_id JOIN inventory i ON p.product_id = i.product_id WHERE s.lead_time_days < (SELECT AVG(lead_time_days) FROM suppliers) AND i.qty_on_hand < i.reorder_point",
    ),
    (
        "extra",
        "For each carrier, find the fastest delivered order_id (lowest delivery_days, tie-break by lowest shipping_cost).",
        "WITH ranked AS (SELECT carrier, order_id, ROW_NUMBER() OVER (PARTITION BY carrier ORDER BY delivery_days ASC, shipping_cost ASC) AS rn FROM shipments WHERE delivery_days IS NOT NULL) SELECT carrier, order_id FROM ranked WHERE rn = 1 ORDER BY carrier",
    ),
    (
        "extra",
        "Compute cumulative units ordered per product ordered by order_date for Optics products.",
        "WITH opt AS (SELECT p.name, o.order_date, o.order_id, oi.qty FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE p.category = 'Optics') SELECT name, order_date, SUM(qty) OVER (PARTITION BY name ORDER BY order_date, order_id) AS cum_qty FROM opt ORDER BY name, order_date, order_id",
    ),
    (
        "extra",
        "Find pairs of distinct products that were bought together in the same order, ordered by co-occurrence count descending.",
        "SELECT p1.sku, p2.sku, COUNT(*) AS cnt FROM order_items a JOIN order_items b ON a.order_id = b.order_id AND a.product_id < b.product_id JOIN products p1 ON a.product_id = p1.product_id JOIN products p2 ON b.product_id = p2.product_id GROUP BY p1.sku, p2.sku ORDER BY cnt DESC, p1.sku, p2.sku",
    ),
    (
        "extra",
        "List customers who have ordered from every active warehouse in their own region.",
        "SELECT c.name FROM customers c WHERE NOT EXISTS (SELECT 1 FROM warehouses w WHERE w.active = 1 AND w.region = c.region AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id AND o.warehouse_id = w.warehouse_id))",
    ),
    (
        "extra",
        "Compute the 2-order moving average of gross order value for delivered orders ordered by order_date.",
        "WITH g AS (SELECT o.order_id, o.order_date, SUM(oi.qty * oi.unit_price) AS gross FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'delivered' GROUP BY o.order_id, o.order_date) SELECT order_id, AVG(gross) OVER (ORDER BY order_date, order_id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS ma2 FROM g ORDER BY order_date, order_id",
    ),
    (
        "extra",
        "Find categories where delivered gross profit exceeds 2000 and total reorder deficit (SUM(MAX(0, reorder_point - qty_on_hand))) is positive.",
        "WITH prof AS (SELECT p.category, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost)) AS gp FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'delivered' GROUP BY p.category), def AS (SELECT p.category, SUM(CASE WHEN i.reorder_point > i.qty_on_hand THEN i.reorder_point - i.qty_on_hand ELSE 0 END) AS deficit FROM products p JOIN inventory i ON p.product_id = i.product_id GROUP BY p.category) SELECT prof.category FROM prof JOIN def ON prof.category = def.category WHERE prof.gp > 2000 AND def.deficit > 0",
    ),
    (
        "extra",
        "For each customer segment, report the ratio of delivered orders to total orders placed by that segment.",
        "SELECT c.segment, SUM(CASE WHEN o.status = 'delivered' THEN 1.0 ELSE 0.0 END) / COUNT(o.order_id) FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.segment",
    ),
    (
        "extra",
        "List the top 3 products by total net profit minus proportional shipping cost (split evenly across line items per order).",
        "WITH item_cnt AS (SELECT order_id, COUNT(*) AS n_items FROM order_items GROUP BY order_id) SELECT p.name, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost) - sh.shipping_cost / ic.n_items) AS adj_profit FROM products p JOIN order_items oi ON p.product_id = oi.product_id JOIN orders o ON oi.order_id = o.order_id JOIN shipments sh ON o.order_id = sh.order_id JOIN item_cnt ic ON o.order_id = ic.order_id WHERE o.status = 'delivered' GROUP BY p.product_id, p.name ORDER BY adj_profit DESC LIMIT 3",
    ),
    (
        "extra",
        "Return each supplier's highest-margin product SKU using FIRST_VALUE or ROW_NUMBER.",
        "WITH ranked AS (SELECT supplier_id, sku, ROW_NUMBER() OVER (PARTITION BY supplier_id ORDER BY (unit_price - unit_cost) DESC, sku ASC) AS rn FROM products) SELECT s.name, r.sku FROM ranked r JOIN suppliers s ON r.supplier_id = s.supplier_id WHERE r.rn = 1 ORDER BY s.name",
    ),
    (
        "extra",
        "Identify the month (YYYY-MM) with the highest net profit after shipping across delivered orders.",
        "WITH lp AS (SELECT o.order_id, substr(o.order_date, 1, 7) AS ym, SUM(oi.qty * (oi.unit_price * (1.0 - o.discount_pct) - p.unit_cost)) AS gp FROM orders o JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id WHERE o.status = 'delivered' GROUP BY o.order_id, ym) SELECT lp.ym FROM lp JOIN shipments sh ON lp.order_id = sh.order_id GROUP BY lp.ym ORDER BY SUM(lp.gp - sh.shipping_cost) DESC LIMIT 1",
    ),
]


def prepare_custom_heldout(db_dir: Path, out_jsonl: Path) -> list[Task]:
    """Build the custom held-out SQLite DB and export all 108 verified tasks to JSONL."""
    build_heldout_db(db_dir)
    tasks = [
        Task(
            id=f"custom_{i:03d}",
            dataset="custom_heldout",
            difficulty=diff,
            question=q,
            db_id="logistics_heldout",
            schema_text=SCHEMA_SQL,
            gold_sql=sql,
        )
        for i, (diff, q, sql) in enumerate(_HELDOUT_SPECS, start=1)
    ]
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(t.model_dump_json() + "\n")
    return tasks
