"""Проверки логики решений скрипта выкатки."""

from scripts.deploy.rollout import (
    Thresholds,
    TrackMetrics,
    evaluate,
    virtual_service_routes,
)


def test_healthy_canary_passes():
    canary = TrackMetrics(requests=500, error_rate=0.001, p95_seconds=0.05)
    stable = TrackMetrics(requests=5000, error_rate=0.0, p95_seconds=0.04)
    healthy, problems = evaluate(canary, stable, Thresholds())
    assert healthy and not problems


def test_errors_fail_canary():
    canary = TrackMetrics(requests=500, error_rate=0.05, p95_seconds=0.05)
    healthy, problems = evaluate(canary, None, Thresholds())
    assert not healthy
    assert "доля ошибок" in problems[0]


def test_slow_canary_fails_against_stable():
    canary = TrackMetrics(requests=500, error_rate=0.0, p95_seconds=0.2)
    stable = TrackMetrics(requests=5000, error_rate=0.0, p95_seconds=0.05)
    healthy, problems = evaluate(canary, stable, Thresholds())
    assert not healthy
    assert "раза" in problems[0]


def test_low_traffic_is_not_a_failure():
    canary = TrackMetrics(requests=3, error_rate=1.0, p95_seconds=5)
    healthy, _ = evaluate(canary, None, Thresholds())
    assert healthy


def test_routes_weights_and_mirror():
    routes = virtual_service_routes(90, 10)
    main = routes[1]
    assert [r["weight"] for r in main["route"]] == [90, 10]
    assert "mirror" not in main
    shadow = virtual_service_routes(100, 0, mirror_percent=100)[1]
    assert shadow["mirror"]["subset"] == "canary"
