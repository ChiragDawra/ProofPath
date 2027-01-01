from datetime import date, timedelta

from proofpath.catalog import get_catalog
from proofpath.contracts import Gap, Skill
from proofpath.evidence import Requirement
from proofpath.scheduler import (
    add_review,
    apply_statuses,
    build_plan,
    draft_objectives,
    find_objective,
    order_gaps,
)
from proofpath.scoring import score, weight

CATALOG = get_catalog()
START = date(2027, 1, 4)


def skill(sid, status, confidence=0.0):
    return Skill(id=sid, name=sid, status=status, confidence=confidence, in_target_role=True)


def gap(sid, w=3.0):
    name = CATALOG.skills[sid].name if sid in CATALOG.skills else sid
    return Gap(skill_id=sid, skill=name, weight=w, points_available=1, reason="", evidence_ids=[])


def make_plan(*skills, weeks=6, hours=10):
    drafts = draft_objectives([gap(s) for s in skills], hours, CATALOG)
    return build_plan(drafts, START, START + timedelta(weeks=weeks), hours, 1, CATALOG)


def where(plan):
    return {o.id: w.number for w in plan.weeks for o in w.objectives}


def within_capacity(plan):
    return all(
        sum(o.hours for o in w.objectives if o.status != "done") == w.hours <= w.capacity
        for w in plan.weeks
    )


def test_worked_example_from_the_design():
    requirements = [
        Requirement("docker", "Docker", "required", 2, weight("required", 2)),
        Requirement("kubernetes", "Kubernetes", "required", 3, weight("required", 3)),
        Requirement("terraform", "Terraform", "required", 1, weight("required", 1)),
        Requirement("github-actions", "GitHub Actions", "preferred", 1, weight("preferred", 1)),
        Requirement("prometheus", "Prometheus", "preferred", 1, weight("preferred", 1)),
    ]
    skills = [
        skill("docker", "proven", 0.9),
        skill("terraform", "proven", 0.8),
        skill("github-actions", "proven", 0.9),
        skill("prometheus", "missing"),
    ]
    before = score(requirements, [*skills, skill("kubernetes", "claimed")])
    after = score(requirements, [*skills, skill("kubernetes", "proven", 0.7)])
    assert (before.readiness, after.readiness) == (63, 82)
    assert [g.skill_id for g in before.gaps] == ["kubernetes", "prometheus"]


def test_weight_stops_growing_after_three_extra_mentions():
    assert weight("required", 4) == weight("required", 40) == 4.5


def test_prerequisites_come_first_and_weeks_are_never_overfull():
    plan = make_plan("kubernetes", "docker", "linux")
    at = where(plan)
    assert at["obj_linux_2"] <= at["obj_docker_1"] <= at["obj_docker_2"] <= at["obj_kubernetes_1"]
    assert within_capacity(plan)


def test_objectives_fit_very_small_weeks():
    plan = make_plan("docker", weeks=10, hours=1)
    assert within_capacity(plan)
    assert len(where(plan)) == 8


def test_work_that_does_not_fit_is_listed_not_dropped():
    plan = make_plan("kubernetes", "docker", "terraform", weeks=1)
    planned = sum(o.hours for w in plan.weeks for o in w.objectives)
    total = sum(CATALOG.skills[s].hours for s in ("kubernetes", "docker", "terraform"))
    assert planned + sum(u.hours for u in plan.unscheduled) == total
    # Kubernetes needs Docker, so it must not be planned without it.
    assert ("obj_kubernetes_1" in where(plan)) <= ("obj_docker_2" in where(plan))


def test_part_week_before_the_deadline_has_fewer_hours():
    plan = build_plan([], START, START + timedelta(days=10), 14, 1, CATALOG)
    assert [w.capacity for w in plan.weeks] == [14, 6]


def test_skill_outside_the_catalog_gets_no_links():
    plan = make_plan("temporal")
    objective = find_objective(plan, "obj_temporal_1")
    assert objective.resources == []
    assert "temporal" in objective.build_task.task


def test_skill_outside_the_catalog_waits_for_what_it_may_build_on():
    gaps = [gap("argo-cd"), gap("kubernetes"), gap("grafana", 1.5)]
    order = [g.skill_id for g in order_gaps(gaps, CATALOG)]
    assert order == ["kubernetes", "argo-cd", "grafana"]


def test_review_goes_to_next_week_and_moves_the_least_important_work():
    plan = make_plan("docker", "terraform", "linux", hours=8)
    first = plan.weeks[0].objectives[0]
    changes = add_review(plan, first, ["Permissions"], CATALOG.skills["linux"].easier)
    review = next(o for o in plan.weeks[1].objectives if o.kind == "review")
    assert review.hours == 1 and review.concepts == ["Permissions"]
    assert review.resources == [CATALOG.skills["linux"].easier]
    assert within_capacity(plan)
    assert "week 2" in changes[0]


def test_same_concept_is_not_reviewed_twice():
    plan = make_plan("docker")
    o = find_objective(plan, "obj_docker_1")
    add_review(plan, o, ["Volumes"], None)
    assert add_review(plan, o, ["Volumes"], None) == []
    assert add_review(plan, o, ["Volumes", "Images and layers"], None) != []
    reviews = [x for w in plan.weeks for x in w.objectives if x.kind == "review"]
    assert len(reviews) == 1
    assert reviews[0].concepts == ["Volumes", "Images and layers"]


def test_review_in_the_last_week_stays_in_it():
    plan = make_plan("docker-compose", weeks=1)
    add_review(plan, find_objective(plan, "obj_docker-compose_1"), ["Networks"], None)
    assert within_capacity(plan)
    assert where(plan)["obj_docker-compose_review_1"] == 1


def test_proven_skill_completes_its_objectives_and_lost_evidence_reopens_them():
    plan = make_plan("docker")
    assert apply_statuses(plan, {"docker"}) == ["obj_docker_1", "obj_docker_2"]
    assert all(w.hours == 0 for w in plan.weeks)
    assert apply_statuses(plan, set()) == []
    assert find_objective(plan, "obj_docker_1").status == "todo"
