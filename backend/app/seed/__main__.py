"""CLI: python -m app.seed  (drops and reseeds the demo database)."""
from app.seed import reset_demo_data

if __name__ == "__main__":
    summary = reset_demo_data()
    print("BizPilot demo data seeded:", summary)
