import numpy as np


def dirt(ao, curvature, noise, amount, contrast, noise_strength):
    # Contact deposition needs a sheltered surface. Scale the available
    # cavity instead of adding an offset that also dirties open faces.
    cavity = np.clip(1 - ao, 0, 1)
    shelter = cavity * (1 - .65 * np.clip(curvature, 0, 1))
    value = shelter * (2 * amount) * (1 + (np.clip(noise, 0, 1) - .5) * noise_strength)
    return np.clip(value * contrast, 0, 1)
