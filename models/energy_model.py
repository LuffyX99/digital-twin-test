from sklearn.linear_model import LinearRegression
import numpy as np

class EnergyModel:
    def __init__(self):
        self.model = LinearRegression().fit(np.arange(1, 25).reshape(-1, 1), np.array([42, 40, 39, 38, 36, 34, 31, 28, 26, 30, 35, 43, 49, 54, 58, 61, 59, 55, 51, 48, 45, 44, 43, 42]))

    def forecast(self, periods=7):
        start = 25
        return [round(float(value), 2) for value in self.model.predict(np.arange(start, start + periods).reshape(-1, 1))]
