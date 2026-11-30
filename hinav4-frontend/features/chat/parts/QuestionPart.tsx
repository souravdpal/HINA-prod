"use client";

import { useState } from "react";
import { Check, CircleHelp, ShieldCheck } from "lucide-react";
import type { Part } from "../state";

type Question = Extract<Part, { kind: "question" }>;

export function QuestionPart({ part, onQuestionAnswer }: {
  part: Question;
  onQuestionAnswer?: (questionId: string, answer: string) => void;
}) {
  const [customAnswer, setCustomAnswer] = useState("");
  const answered = Boolean(part.answered);
  const Icon = part.questionKind === "approval" ? ShieldCheck : CircleHelp;
  return <section className="part inline-question" aria-label={part.questionKind === "approval" ? "Approval needed" : "Hina needs a choice"}>
    <div className="inline-question-heading"><Icon size={16} aria-hidden />
      <strong>{part.questionKind === "approval" ? "Approval needed" : "Quick question"}</strong>
      {answered && <span className="inline-question-answered"><Check size={13} aria-hidden /> Answered</span>}
    </div>
    <p>{part.prompt}</p>
    {!answered && <div className="inline-question-options">
      {part.options.map((option) => <button key={option} type="button" onClick={() => onQuestionAnswer?.(part.questionId, option)}>{option}</button>)}
    </div>}
    {!answered && part.allowFreeText && <form className="inline-question-freeform" onSubmit={(event) => {
      event.preventDefault();
      const answer = customAnswer.trim();
      if (answer) onQuestionAnswer?.(part.questionId, answer);
    }}>
      <input value={customAnswer} onChange={(event) => setCustomAnswer(event.currentTarget.value)} aria-label="Your answer" placeholder="Or type your answer" />
      <button type="submit" disabled={!customAnswer.trim()}>Send</button>
    </form>}
    {answered && <div className="inline-question-result">{part.answered}</div>}
  </section>;
}
