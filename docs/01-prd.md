# 1. Product requirements

## Problem

Learning tools build a roadmap from what a resume claims. Resumes overstate some skills and leave
others out, so people study things they already know and miss the gaps that matter for the job.

## Product

ProofPath reads a person's public GitHub to check which skills their code supports. It compares
that with a target role, plans only what is missing, and updates the plan when they push new code
or struggle on a quiz.

## Users

- **Primary:** a student or early-career developer with a resume, public repositories and a target
  role.
- **Judge:** has about three minutes and needs to see the plan change because of something the
  user did.

## The three skill statuses

| Status | Meaning |
|---|---|
| **Proven** | At least one piece of evidence in their code passed every check |
| **Claimed** | On the resume, but no evidence passed |
| **Missing** | The job needs it, and it is neither on the resume nor supported by code |

**Struggling** is a separate tag on a concept within a skill. It can sit alongside any status.

## Must ship

| # | Feature | Done when |
|---|---|---|
| F1 | Onboarding | A user submits a resume PDF, GitHub username, job description or preset role, hours per week and deadline. Bad input gets a specific message. |
| F2 | Skill map | Every skill has a status. Every Proven skill has a link that opens the exact file and line. |
| F3 | Gap analysis | A readiness score from 0 to 100 and a ranked gap list. The user can see how the score was worked out. |
| F4 | Weekly plan | No week exceeds the stated hours. Each objective has 2 to 3 resources and one build task. Anything that does not fit before the deadline is listed, not hidden. |
| F5 | Quiz | Each quiz has 4 multiple-choice questions and 1 code question. A wrong answer tags the concept and adds a review session to the plan. |
| F6 | Re-scan | After a qualifying push, one click moves the skill to Proven, raises the score and marks that skill's first goal done. Later goals need their quiz. |
| F7 | Progress report | Shows acquired, in progress, remaining and next steps, with evidence links. |
| F8 | Ask ProofPath | Answers cite the user's own data. If the data does not cover the question, it says so. |

## Targets

| Measure | Target |
|---|---|
| Proven skills without a valid evidence link | 0, enforced in code and in the database |
| First skill map, 36-repo account | Under 90 seconds |
| Re-scan after one push | Under 10 seconds |
| Same inputs, same evidence | Same readiness score every time |

## Not building

Certificate checks, accounts and passwords, payments, a mobile app, private repositories, and
GitHub organisation repositories.

**Only after F1 to F8 work end to end:** interview questions from the user's repos, a PDF or email
report, and comparing two roles.

## Known limits we state openly

- **We do not verify who owns the GitHub account.** Anyone can type any username. The report says
  "based on public GitHub account X".
- **Evidence shows that someone used a skill, not how good they are at it.** Confidence reflects
  the strength of the evidence, not expertise.
- **Work in private or employer repositories is invisible.** Those skills stay Claimed, and the UI
  explains why.
