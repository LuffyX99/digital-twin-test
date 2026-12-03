from sklearn.ensemble import RandomForestClassifier
import numpy as np

class MaintenanceModel:
    """Small explainable demo model trained on synthetic equipment patterns."""
    def __init__(self):
        self.model = RandomForestClassifier(n_estimators=30, random_state=42)
        features = np.array([[1, 1000, 95], [3, 3500, 78], [8, 9000, 48], [11, 12000, 30], [5, 5000, 65], [2, 1800, 90]])
        labels = np.array([0, 0, 1, 2, 1, 0])
        self.model.fit(features, labels)

    def predict(self, age_years, operating_hours, health_score):
        probabilities = self.predict_proba(age_years, operating_hours, health_score)
        return max(probabilities, key=probabilities.get)

    def predict_proba(self, age_years, operating_hours, health_score):
        labels = ["Normal", "Maintenance Required", "High Failure Risk"]
        probabilities = self.model.predict_proba([[age_years, operating_hours, health_score]])[0]
        return {labels[int(label)]: float(probability) for label, probability in zip(self.model.classes_, probabilities)}
