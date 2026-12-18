---
name: own-it
description: Check that I understand a topic, or a proposal an agent helped me write, well enough to present it as my own.
disable-model-invocation: true
argument-hint: "[topic, proposal file or pasted text]"
---

# Own it

The user presents only what they can explain without you. An agent's claim built on a biased sample once went into a requirement this way, unnoticed until someone dug deeper. Run a **teach-back**: the user explains, you judge. You add to their understanding, and you never stand in for it.

Pick the mode from the argument:

- **Early:** the argument names a topic, and no proposal exists yet. Run the bar check only. It tells the user whether they know enough to steer agents on the topic.
- **Before sending:** a proposal exists. It is a file path, pasted text, or, with no argument, the latest proposal in this conversation. Run the bar check, then the claim check.

## 1. Brief a fresh subagent

Dispatch one subagent with a fresh context. Give it the topic or the proposal text, and the sources the work rests on: files, docs, decision records, queries and tickets. Keep this conversation out of the brief, so the subagent reads the sources free of the framing that produced the proposal. Brief it to treat the proposal as one candidate, not a conclusion to confirm. If you cannot dispatch a subagent, do this step yourself and tell the user the check is anchored on this conversation.

The subagent returns:

- **Bar questions:** one per part of the **bar**, each with a model answer from the sources.
  - *Today:* what the system does now, and why it was built that way.
  - *How often:* how often today's behaviour is right, measured on a fair sample, not only on the cases someone flagged.
  - *Owner:* who owns the area, and the objection they would raise to the change.
- **Key claims**, before sending only: at most three claims the proposal stands on, weakest evidence first. Tag each one:
  - *measured:* with the sample size and how the sample was picked
  - *read:* in code or docs, with the place
  - *inferred:* reasoned, not observed

  With each claim comes the strongest objection to it, and a model answer to that objection.

Every model answer cites its source: a file and line, a query, or a section of a doc. When the sources cannot answer a bar question, such as no data on how often, the model answer says so. That is a gap in itself.

Then add the facts only this conversation holds, such as a filter that picked a sample, and mark each as yours. The step is done when every part of the bar has a question and a model answer, and every key claim has a tag and an objection.

## 2. Teach-back

Ask one question at a time: the bar first, then the claims. For a claim, show the claim and its tag. Ask why it is true, in the user's words, and what result would prove it wrong: its **falsifier**. Then put the strongest objection and ask for the user's answer to it.

End each turn on the question. Leave out hints, examples and encouragement that point at the answer. Keep the model answer hidden until the user has answered. Judge each answer against the model answer. If the user disputes a model answer, read its source again before you judge: the model answer can be wrong. Credit the user only with what they said.

Judge two things apart, and state both: whether the claim **holds**, from the sources, and whether the user **understands** it, from their answer. An answer passes when it:

- names the evidence and where it stops, such as "40 rows, all from the error report"
- agrees with the sources
- gives a falsifier someone could actually run
- meets the strongest objection, for a claim

An answer that restates the claim fails. After a fail, name the gap in one or two sentences. Explain only when the user asks, or propose the check that would settle it, such as "sample 300 rows at random". The user decides whether to run that check, outside this skill. Then the user explains again, in their own words.

The step is done when every question has a pass, or a fail the user accepts.

## 3. Outcome

- **Bar failed:** stop before the claims. List the gaps. Nothing goes out, or the proposal becomes questions for the area's owner. If a gap is a body of knowledge rather than one fact, suggest in one line a `/teach` mission that would close it.
- **Bar passed:** rewrite the proposal. A claim that holds and that the user understands stays a statement, and its "why" is the user's own explanation, tidied only for language. Any other claim becomes an open question with the check that would settle it. To turn a question back into a statement, the user closes the gap and runs `own-it` again.

In early mode, turn each gap into a check that can run now, such as a random sample or a query. Offer to run those checks before any proposal is drafted, run the ones the user picks, and show the results. The user steers from them. Suggest `/teach` where a gap is a body of knowledge.

Write the result where the proposal lives: edit the file this session wrote, or give the text in your reply. Sending, posting and committing stay with the user.
