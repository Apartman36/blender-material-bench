from copy import deepcopy


def resolve(design, scenario_ids=()):
    assignments = deepcopy(design["assignments"])
    scenarios = {s["id"]: s for s in design["scenarios"]}
    for key in scenario_ids:
        if key not in scenarios:
            raise ValueError(f"Unknown scenario: {key}")
        assignments.update(scenarios[key]["overrides"])
    return assignments
