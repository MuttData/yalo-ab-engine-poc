"""Frequentist and Bayesian statistical tests for binary conversion metrics."""

import math
import random


def _norm_cdf(x: float) -> float:
    """
    Standard normal cumulative distribution function.

    Uses ``math.erfc`` to avoid a scipy dependency.

    Parameters
    ----------
    x : float
        Value at which to evaluate the CDF.

    Returns
    -------
    float
        Probability P(Z ≤ x) for Z ~ N(0, 1).
    """
    return 0.5 * math.erfc(-x / math.sqrt(2))


def two_proportion_z_test(
    n_a: int,
    conv_a: int,
    n_b: int,
    conv_b: int,
    alpha: float = 0.05,
) -> tuple[float, float, float, float, bool]:
    """
    Two-proportion z-test comparing conversion rates of two independent groups.

    Uses a pooled standard error under H₀: p_A = p_B.

    Parameters
    ----------
    n_a : int
        Total users in group A.
    conv_a : int
        Converted users in group A.
    n_b : int
        Total users in group B.
    conv_b : int
        Converted users in group B.
    alpha : float, optional
        Significance level. Default is ``0.05``.

    Returns
    -------
    rate_a : float
        Observed conversion rate of group A.
    rate_b : float
        Observed conversion rate of group B.
    z_score : float
        Test statistic (B − A) / SE_pool.
    p_value : float
        Two-tailed p-value.
    is_significant : bool
        ``True`` when ``p_value < alpha``.
    """
    if n_a == 0 or n_b == 0:
        return 0.0, 0.0, 0.0, 1.0, False

    p_a = conv_a / n_a
    p_b = conv_b / n_b
    p_pool = (conv_a + conv_b) / (n_a + n_b)
    se = math.sqrt(p_pool * (1 - p_pool) * (1 / n_a + 1 / n_b))

    if se == 0:
        return p_a, p_b, 0.0, 1.0, False

    z = (p_b - p_a) / se
    p_value = 2 * (1 - _norm_cdf(abs(z)))
    return p_a, p_b, round(z, 4), round(p_value, 6), p_value < alpha


def bayesian_beta_test(
    n_a: int,
    conv_a: int,
    n_b: int,
    conv_b: int,
    n_samples: int = 10_000,
) -> float:
    """
    Estimate P(B > A) via Monte Carlo sampling from Beta posteriors.

    Assumes a uniform Beta(1, 1) prior for both groups.

    Parameters
    ----------
    n_a : int
        Total users in group A.
    conv_a : int
        Converted users in group A.
    n_b : int
        Total users in group B.
    conv_b : int
        Converted users in group B.
    n_samples : int, optional
        Number of Monte Carlo draws. Default is ``10_000``.

    Returns
    -------
    float
        Estimated probability that group B's true conversion rate exceeds
        group A's, rounded to 4 decimal places.
    """
    alpha_a, beta_a = conv_a + 1, max(n_a - conv_a + 1, 1)
    alpha_b, beta_b = conv_b + 1, max(n_b - conv_b + 1, 1)
    wins = sum(
        random.betavariate(alpha_b, beta_b) > random.betavariate(alpha_a, beta_a)
        for _ in range(n_samples)
    )
    return round(wins / n_samples, 4)
