EXPERIMENT_FAILED = lambda err: {
    "experiment": None,
    "error": str(err),
}

EXPERIMENT_CREATED = lambda experiment: {
    "experiment": experiment,
    "error": None,
}

EXPERIMENT_EXECUTION_FAILED = lambda err: {
    "results": None,
    "error": str(err),
}

EXPERIMENT_EXECUTED_SUCCESSFULLY = lambda results: {
    "results": results,
    "error": None,
}
