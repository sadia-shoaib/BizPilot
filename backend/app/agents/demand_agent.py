"""Demand Intelligence Agent: forecasting and demand-driven recommendations."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName
from app.models.catalog import Product
from app.services import forecasting, insights


class DemandAgent(BaseAgent):
    name = AgentName.DEMAND.value
    purpose = "Forecasts customer demand, explains patterns and recommends preparation quantities."
    tools = ["get_demand_forecast", "get_product_sales", "get_sales_summary"]

    def forecast(
        self,
        days_ahead: int = 1,
        product_ids: Optional[Iterable[int]] = None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        self.log(
            f"Started demand forecasting for the next {days_ahead} day(s).",
            event_type="task_started",
            workflow_id=workflow_id,
        )
        results = forecasting.generate_forecasts(self.db, days_ahead=days_ahead, product_ids=product_ids)
        weekday = (date.today() + timedelta(days=1)).strftime("%A")
        top = sorted(results, key=lambda r: r["predicted_quantity"], reverse=True)[:3]
        self.log(
            "Forecast complete: "
            + ", ".join(f"{r['product_name']} ~{r['predicted_quantity']:.0f}" for r in top)
            + f" units for {weekday}.",
            event_type="decision",
            tool="get_demand_forecast",
            detail={
                "forecasts": [
                    {
                        "product": r["product_name"],
                        "predicted": r["predicted_quantity"],
                        "confidence": r["confidence"],
                        "model": r["model_name"],
                    }
                    for r in results
                ]
            },
            workflow_id=workflow_id,
        )
        return {
            "forecasts": results,
            "summary": self._summary(results),
        }

    def _summary(self, results: List[dict]) -> str:
        if not results:
            return "Not enough completed sales to forecast demand yet."
        total_units = sum(r["predicted_quantity"] for r in results)
        top = max(results, key=lambda r: r["predicted_quantity"])
        avg_conf = sum(r["confidence"] for r in results) / len(results)
        return (
            f"Predicted total demand is {total_units:.0f} units, led by {top['product_name']} "
            f"at ~{top['predicted_quantity']:.0f} units. Average model confidence is {avg_conf*100:.0f}%."
        )

    def generate_recommendations(self, workflow_id: Optional[int] = None) -> List:
        recs = insights.analyze_demand(self.db)
        recs.extend(insights.analyze_slow_movers(self.db))
        for rec in recs:
            self.log(
                f"Recommendation created: {rec.title}",
                event_type="recommendation",
                detail={"recommendation_id": rec.id, "priority": rec.priority},
                workflow_id=workflow_id,
            )
        return recs

    def projected_requirements(self, forecasts: List[dict]) -> Dict[int, float]:
        """Convert per-product unit forecasts into ingredient requirements."""
        requirements: Dict[int, float] = {}
        for forecast in forecasts:
            product_id = forecast["product_id"]
            product = self.db.get(Product, product_id)
            if product is None:
                continue
            for recipe in product.recipe_items:
                requirements[recipe.ingredient_id] = round(
                    requirements.get(recipe.ingredient_id, 0.0)
                    + recipe.quantity * forecast["predicted_quantity"],
                    3,
                )
        return requirements
