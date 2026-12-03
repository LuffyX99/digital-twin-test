import logging
from functools import lru_cache

from datetime import datetime

import database
from services.college_integration import verified_location

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _maintenance_model():
    try:
        from models.maintenance_model import MaintenanceModel
    except ModuleNotFoundError as error:
        if error.name not in {"numpy", "sklearn"}:
            raise
        logger.warning("Optional ML dependencies are missing; using the maintenance risk score.")
        return None
    return MaintenanceModel()


def refresh_predictions():
    equipment = []
    for item in database.find("equipment"):
        college_entity_id = item.get("college_entity_id")
        if (
            item.get("source") == "Real"
            and item.get("verification_status") == "Verified"
            and isinstance(college_entity_id, str)
            and verified_location(item.get("building_id"), college_entity_id)
        ):
            equipment.append(item)
    buildings = {
        item["id"]: item["name"]
        for item in database.find("buildings", projection={"id": 1, "name": 1})
    }
    predictions = []
    model = _maintenance_model()
    for item in equipment:
        item["building_name"] = buildings.get(item["building_id"], "Unknown building")
        if model:
            probabilities = model.predict_proba(item["age_years"], item["operating_hours"], item["health_score"])
            prediction = max(probabilities, key=probabilities.get)
            risk = probabilities["Maintenance Required"] + probabilities["High Failure Risk"]
            model_source = "Random forest classification"
        else:
            risk = min(.96, max(.04, item["age_years"] / 16 * .45 + item["operating_hours"] / 12000 * .3 + (100 - item["health_score"]) / 100 * .45))
            prediction = "High Failure Risk" if risk >= .7 else "Maintenance Required" if risk >= .42 else "Normal"
            model_source = "Explainable risk score (ML dependencies unavailable)"
        risk = round(risk, 3)
        database.insert("maintenance_predictions", {
            "equipment_id": item["id"],
            "prediction": prediction,
            "probability": risk,
            "predicted_at": datetime.utcnow().isoformat(),
        })
        predictions.append({**item, "prediction": prediction, "probability": round(risk * 100, 1), "model_source": model_source})
    return predictions
