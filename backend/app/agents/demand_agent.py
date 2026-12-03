"""Demand Intelligence Agent: forecasting, pattern analysis, and demand-driven operations."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from typing import Any, Dict, Iterable, List, Optional

from app.agents.base import BaseAgent
from app.models.base import AgentName, OrderStatus
from app.models.catalog import Ingredient, Product, RecipeItem
from app.schemas.ai import AgentMessagePayload
from app.services import forecasting, insights


class DemandAgent(BaseAgent):
    name = AgentName.DEMAND.value
    purpose = "Forecasts customer demand, analyzes sales trends/anomalies, and prepares ingredient requirements for inventory."
    tools = ["get_demand_forecast", "get_product_sales", "get_sales_summary"]

    def analyze_demand_patterns(self, days: int = 30, workflow_id: Optional[int] = None) -> dict:
        """Analyze historical sales velocity, trends, day-of-week seasonality, and demand fluctuations."""
        self.log(
            f"Analyzing sales demand patterns over the last {days} days.",
            event_type="analysis",
            tool="get_sales_summary",
            workflow_id=workflow_id,
        )
        daily_sales = forecasting.product_daily_sales(self.db, days=days)
        business_sales = forecasting.business_daily_sales(self.db, days=days)

        today = datetime.utcnow().date()
        date_list = [today - timedelta(days=days - 1 - i) for i in range(days)]
        daily_units = [business_sales.get(d, {}).get("items", 0) for d in date_list]

        total_units = sum(daily_units)
        avg_daily = total_units / max(len(daily_units), 1)

        # Trend analysis: compare recent 7 days to prior 7 days
        recent_7 = sum(daily_units[-7:])
        prior_7 = sum(daily_units[-14:-7]) if len(daily_units) >= 14 else recent_7
        growth_rate = ((recent_7 - prior_7) / max(prior_7, 1.0)) * 100.0 if prior_7 else 0.0

        if growth_rate > 5.0:
            trend = "increasing"
        elif growth_rate < -5.0:
            trend = "decreasing"
        else:
            trend = "stable"

        # Day of week pattern
        dow_totals: Dict[int, List[float]] = {d: [] for d in range(7)}
        for d, u in zip(date_list, daily_units):
            dow_totals[d.weekday()].append(u)
        dow_avg = {
            ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][dow]: (
                round(sum(vals) / len(vals), 1) if vals else 0.0
            )
            for dow, vals in dow_totals.items()
        }
        peak_day = max(dow_avg.items(), key=lambda kv: kv[1])[0] if dow_avg else "Monday"

        # Detect fluctuations / anomalies (spikes > 1.5x mean or drops < 0.4x mean)
        anomalies = []
        for d, u in zip(date_list, daily_units):
            if avg_daily > 0 and u >= avg_daily * 1.5:
                anomalies.append({
                    "date": d.isoformat(),
                    "units": u,
                    "type": "surge",
                    "deviation_pct": round(((u - avg_daily) / avg_daily) * 100, 1),
                })
            elif avg_daily > 5 and u <= avg_daily * 0.4:
                anomalies.append({
                    "date": d.isoformat(),
                    "units": u,
                    "type": "dip",
                    "deviation_pct": round(((u - avg_daily) / avg_daily) * 100, 1),
                })

        # Calculate volatility score
        import math
        variance = sum((u - avg_daily) ** 2 for u in daily_units) / max(len(daily_units), 1)
        volatility = round(math.sqrt(variance) / max(avg_daily, 1.0), 3)

        summary = (
            f"Over {days} days, average daily demand is {avg_daily:.1f} units. "
            f"Recent demand is {trend} ({growth_rate:+.1f}% vs previous week). "
            f"Peak sales day is {peak_day}. "
            f"Identified {len(anomalies)} demand anomaly/surge event(s) with volatility index {volatility}."
        )

        analysis_payload = {
            "period_days": days,
            "average_daily_volume": round(avg_daily, 2),
            "total_volume": total_units,
            "total_units": total_units,
            "total_orders": sum(len(sales_data.get(d, [])) for d in date_list) if 'sales_data' in locals() else total_units,
            "trend": trend,
            "trend_direction": trend,
            "growth_rate_pct": round(growth_rate, 2),
            "peak_day": peak_day,
            "day_of_week_pattern": dow_avg,
            "anomalies": anomalies,
            "volatility": volatility,
            "volatility_index": volatility,
            "summary": summary,
        }

        self.record_observation(
            summary=f"Demand pattern analysis: {trend} trend, peak day {peak_day}, volatility {volatility}",
            evidence={"average_daily": avg_daily, "growth_rate": growth_rate, "anomalies_count": len(anomalies)},
            workflow_id=workflow_id,
            mode="llm_reasoning" if self.is_ai_enabled() else "deterministic",
        )
        if self.is_ai_enabled():
            ai_exp = self.explain_anomalies_with_ai(analysis_payload, workflow_id=workflow_id)
            analysis_payload["ai_narrative"] = ai_exp.get("business_narrative", "")
            analysis_payload["ai_recommendations"] = ai_exp.get("actionable_recommendations", [])
            analysis_payload["mode"] = "llm_reasoning"
        return analysis_payload

    def explain_anomalies_with_ai(
        self,
        analysis_payload: Dict[str, Any],
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Use configured LLMProvider to interpret historical demand trends and anomalies."""
        llm = self.get_ai_provider(provider)
        prompt = (
            f"Analyze this statistical canteen demand report and explain anomalies and operational actions.\n"
            f"Trend: {analysis_payload.get('trend')}, Growth: {analysis_payload.get('growth_rate_pct')}%, "
            f"Peak day: {analysis_payload.get('peak_day')}, Volatility: {analysis_payload.get('volatility')}.\n"
            f"Anomalies: {json.dumps(analysis_payload.get('anomalies', [])[:5])}\n"
            f"Return JSON with interpretation, anomalies_detected (list), actionable_recommendations (list), business_narrative."
        )
        res = llm.generate_structured(
            prompt=prompt,
            schema={"type": "object"},
            system_instruction="You are BizPilot Demand Intelligence Agent. Interpret statistical demand patterns concisely.",
        )
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Demand anomaly analysis via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            total_tokens=usage.total_tokens if usage else 0,
            mode="llm_reasoning",
            workflow_id=workflow_id,
        )
        return res

    def interpret_forecast_with_ai(
        self,
        forecasts: List[dict],
        fluctuations: Optional[List[dict]] = None,
        weekday: str = "Monday",
        workflow_id: Optional[int] = None,
        provider=None,
    ) -> Dict[str, Any]:
        """Use configured LLMProvider to interpret Scikit-learn/statistical forecast figures."""
        fluctuations = fluctuations or []
        llm = self.get_ai_provider(provider)
        compact = [
            {"product": f.get("product_name"), "predicted": f.get("predicted_quantity"), "conf": f.get("confidence")}
            for f in forecasts[:10]
        ]
        prompt = (
            f"Interpret these product demand forecasts for {weekday}.\n"
            f"Forecasts: {json.dumps(compact)}\n"
            f"Fluctuations: {json.dumps(fluctuations[:5])}\n"
            f"Return JSON with interpretation, anomalies_detected (list), actionable_recommendations (list), business_narrative."
        )
        res = llm.generate_structured(
            prompt=prompt,
            schema={"type": "object"},
            system_instruction="You are BizPilot Demand Intelligence Agent. Ground interpretations strictly in the forecast figures.",
        )
        usage = getattr(llm, "last_usage", None)
        self.log_llm_execution(
            provider_name=llm.name,
            model_name=llm.model,
            summary=f"Interpreted forecast for {len(forecasts)} item(s) via {llm.name}/{llm.model}",
            duration_ms=getattr(llm, "last_duration_ms", 0.0),
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            total_tokens=usage.total_tokens if usage else 0,
            mode="llm_reasoning",
            workflow_id=workflow_id,
        )
        return res

    def forecast_with_intelligence(
        self,
        days_ahead: int = 1,
        product_ids: Optional[Iterable[int]] = None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Generate forecasts, interpret business implications, and calculate recipe ingredient needs with safety buffers."""
        self.log(
            f"Started intelligent demand forecasting for next {days_ahead} day(s).",
            event_type="task_started",
            workflow_id=workflow_id,
        )
        results = forecasting.generate_forecasts(self.db, days_ahead=days_ahead, product_ids=product_ids)
        target_date = date.today() + timedelta(days=days_ahead)
        weekday = target_date.strftime("%A")

        # Explain business implications and compute confidence
        business_implications: List[str] = []
        fluctuations_detected: List[dict] = []

        total_predicted_units = sum(r["predicted_quantity"] for r in results)
        avg_confidence = (sum(r["confidence"] for r in results) / len(results)) if results else 0.5

        for r in results:
            predicted = r["predicted_quantity"]
            mean = r.get("history_mean", 0.0)
            conf = r.get("confidence", 0.5)

            # Check if surge or anomaly relative to history
            if mean > 0 and predicted >= mean * 1.3:
                fluctuation_type = "surge"
                pct = round(((predicted - mean) / mean) * 100, 1)
                fluctuations_detected.append({
                    "product_id": r["product_id"],
                    "product_name": r["product_name"],
                    "product": r["product_name"],
                    "type": fluctuation_type,
                    "predicted": predicted,
                    "baseline": mean,
                    "change_pct": pct,
                    "ratio": round(predicted / max(mean, 0.1), 2),
                })
                business_implications.append(
                    f"Surge expected for '{r['product_name']}' (~{predicted:.0f} units, +{pct}% vs baseline) "
                    f"driven by {weekday} demand pattern. Priority stock replenishment advised."
                )
            elif mean > 5 and predicted <= mean * 0.7:
                fluctuations_detected.append({
                    "product_id": r["product_id"],
                    "product_name": r["product_name"],
                    "product": r["product_name"],
                    "type": "drop",
                    "predicted": predicted,
                    "baseline": mean,
                    "change_pct": round(((predicted - mean) / mean) * 100, 1),
                    "ratio": round(predicted / max(mean, 0.1), 2),
                })
                business_implications.append(
                    f"Reduced volume projected for '{r['product_name']}' (~{predicted:.0f} units, below baseline). "
                    f"Avoid over-prepping ingredients."
                )

            # Data uncertainty advisory
            if conf < 0.4:
                business_implications.append(
                    f"Low model confidence ({conf*100:.0f}%) for '{r['product_name']}' due to sparse order history. "
                    f"Conservative safety buffer recommended."
                )

        # Ingredient requirements calculation with uncertainty-adjusted safety buffer
        ingredient_map: Dict[int, Dict[str, Any]] = {}
        for forecast in results:
            p_id = forecast["product_id"]
            product = self.db.get(Product, p_id)
            if not product:
                continue
            pred_qty = forecast["predicted_quantity"]
            conf = forecast.get("confidence", 0.5)
            # Higher buffer when confidence is lower
            buffer_pct = max(0.10, min(0.35, (1.0 - conf) * 0.4))

            for recipe in product.recipe_items:
                ing = recipe.ingredient
                if not ing:
                    continue
                base_req = recipe.quantity * pred_qty
                buffer_req = base_req * buffer_pct

                if ing.id not in ingredient_map:
                    ingredient_map[ing.id] = {
                        "ingredient_id": ing.id,
                        "ingredient": ing.name,
                        "unit": ing.unit,
                        "current_stock": ing.current_stock,
                        "min_stock": ing.min_stock,
                        "base_required": 0.0,
                        "buffer_quantity": 0.0,
                        "total_required": 0.0,
                    }
                ingredient_map[ing.id]["base_required"] += base_req
                ingredient_map[ing.id]["buffer_quantity"] += buffer_req
                ingredient_map[ing.id]["total_required"] += (base_req + buffer_req)

        ingredient_requirements = []
        for ing_data in ingredient_map.values():
            ing_data["base_required"] = round(ing_data["base_required"], 3)
            ing_data["buffer_quantity"] = round(ing_data["buffer_quantity"], 3)
            ing_data["total_required"] = round(ing_data["total_required"], 3)
            ingredient_requirements.append(ing_data)

        ai_mode = self.is_ai_enabled()
        ai_interpretation = None
        if ai_mode and results:
            ai_interpretation = self.interpret_forecast_with_ai(
                results, fluctuations_detected, weekday, workflow_id=workflow_id
            )
            if ai_interpretation.get("business_narrative"):
                business_implications.append(str(ai_interpretation["business_narrative"]))

        # Formulate concrete inventory handoff payload
        inventory_handoff = {
            "forecast_horizon_days": days_ahead,
            "target_date": target_date.isoformat(),
            "target_weekday": weekday,
            "total_predicted_units": round(total_predicted_units, 1),
            "overall_confidence": round(avg_confidence, 3),
            "projected_ingredient_requirements": ingredient_requirements,
            "fluctuations_detected": fluctuations_detected,
            "business_implications": business_implications,
            "model_mode": "llm_reasoning" if ai_mode else "deterministic",
        }

        summary = self._summary(results)
        if business_implications:
            summary += f" Key insights: {'; '.join(business_implications[:2])}"

        self.record_observation(
            summary=f"Forecast for {weekday} ({days_ahead}d ahead): ~{total_predicted_units:.0f} units across {len(results)} items.",
            evidence={
                "total_units": total_predicted_units,
                "confidence": avg_confidence,
                "surges_count": len(fluctuations_detected),
                "ingredients_affected": len(ingredient_requirements),
            },
            workflow_id=workflow_id,
            mode="llm_reasoning" if ai_mode else "deterministic",
        )

        return {
            "forecasts": results,
            "summary": summary,
            "ingredient_requirements": ingredient_requirements,
            "inventory_handoff": inventory_handoff,
            "fluctuations": fluctuations_detected,
            "business_implications": business_implications,
            "ai_narrative": ai_interpretation.get("business_narrative") if ai_interpretation else None,
            "confidence": round(avg_confidence, 3),
        }

    def forecast(
        self,
        days_ahead: int = 1,
        product_ids: Optional[Iterable[int]] = None,
        workflow_id: Optional[int] = None,
    ) -> dict:
        """Backward-compatible entry point returning standard forecast dictionary with intelligence enrichment."""
        res = self.forecast_with_intelligence(
            days_ahead=days_ahead, product_ids=product_ids, workflow_id=workflow_id
        )
        return {
            "forecasts": res["forecasts"],
            "summary": res["summary"],
            "requirements": [
                {"ingredient_id": r["ingredient_id"], "required": r["total_required"]}
                for r in res["ingredient_requirements"]
            ],
            "ingredient_requirements": res["ingredient_requirements"],
            "inventory_handoff": res["inventory_handoff"],
            "fluctuations": res["fluctuations"],
            "business_implications": res["business_implications"],
            "confidence": res["confidence"],
        }

    def prepare_inventory_handoff(
        self,
        forecast_result: dict,
        workflow_id: Optional[int] = None,
    ) -> AgentMessagePayload:
        """Formulate and log structured inter-agent handoff message to InventoryAgent."""
        handoff_data = forecast_result.get("inventory_handoff") or forecast_result
        return self.send_message(
            recipient=AgentName.INVENTORY.value,
            message_type="task_delegation",
            summary=(
                f"Demand forecast handoff for {handoff_data.get('target_weekday', 'next period')}: "
                f"{len(handoff_data.get('projected_ingredient_requirements', []))} ingredients projected."
            ),
            workflow_id=workflow_id,
            input_payload={"handoff_type": "demand_forecast_handoff", **handoff_data},
            output_payload={"status": "handed_off"},
            execution_status="success",
        )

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
