/** Short names for the types generated from contracts/openapi.json. */
import type { components } from "./api-types";

type S = components["schemas"];
export type Journey = S["Journey"];
export type JourneyCreated = S["JourneyCreated"];
export type Skill = S["Skill"];
export type Evidence = S["Evidence"];
export type Status = Skill["status"];
export type ProfileResult = S["ProfileResult"];
export type GapResult = S["GapResult"];
export type ScoreLine = S["ScoreLine"];
export type Plan = S["Plan"];
export type Week = S["Week"];
export type Objective = S["Objective"];
export type Quiz = S["Quiz"];
export type Question = Quiz["questions"][number];
export type SubmittedAnswer = S["SubmittedAnswer"];
export type GradeResponse = S["GradeResponse"];
export type GradedAnswer = S["GradedAnswer"];
export type RescanResult = S["RescanResult"];
export type ChatAnswer = S["ChatAnswer"];
export type Report = S["Report"];
