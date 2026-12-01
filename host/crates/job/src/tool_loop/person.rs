use super::*;

impl Job {
    /// `ask_person`: a card in the app with the options and «Decidi tu»; the job waits within its
    /// deadline. No answer, «Decidi tu» or a refusal is a result the model reads.
    pub(super) async fn ask_person(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(gate) = crate::person_questions::installed() else {
            return Ok(Value::from_iter([("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        self.ask_person_with(gate, h, arguments, turn).await
    }

    /// [`Self::ask_person`] through `gate` (tests pass their own).
    pub(crate) async fn ask_person_with(&self, gate: &dyn crate::person_questions::Questions, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        use crate::person_questions as pq;
        if self.with_state(|st| st.tl.questions_asked) >= pq::PER_JOB {
            return Ok(Reason::TooManyQuestions.with_detail("You already asked the person the most questions a job may: decide yourself and say which and why in finish."));
        }
        let question = text::strip(&py::str_or_empty(get(arguments, "question"))).to_string();
        if question.is_empty() || question.chars().count() > pq::QUESTION_CHARS {
            return Ok(Reason::InvalidQuestion.with_detail("Ask one short question (at most 500 characters)."));
        }
        let options = match pq::validated_options(get(arguments, "options")) {
            Ok(options) => options,
            Err(reason) => return Ok(reason.with_detail("Give 2 or 3 different short options (at most 80 characters each).")),
        };
        self.tl(|t| t.questions_asked += 1);
        let chat = self.with_state(|st| st.tl.chat_id.clone());
        let left = (self.remaining(h)? - 30.0).max(0.0).min(self.tcfg().person_wait_s);
        let cancel = h.cancel;
        let asked = monotonic();
        let chosen = pq::wait(gate, &question, &options, &chat, left, &|| cancel.is_set()).await;
        self.pause_clock(monotonic() - asked, "question");
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        let answer = match &chosen {
            pq::Answer::Choice(i) => Some(options[*i].clone()),
            pq::Answer::Text(text) => Some(text.clone()),
            pq::Answer::Arc => None,
        };
        self.history_push(Value::from_iter([("step", json!(turn)), ("phase", s("question")), ("question", s(text::head(&question, 200))), ("answer", answer.clone().map_or(Value::Null, |a| s(&a)))]));
        Ok(match (chosen, answer) {
            (pq::Answer::Text(_), Some(answer)) => Value::from_iter([
                ("ok", json!(true)),
                ("answer", s(&answer)),
                ("written", json!(true)),
                ("detail", s("The person wrote this answer in their own words instead of choosing an option: follow it.")),
            ]),
            (_, Some(answer)) => json!({"ok": true, "answer": answer}),
            (_, None) => Value::from_iter([
                ("ok", json!(true)),
                ("answer", Value::Null),
                ("detail", s("The person left the choice to you or did not answer in time: choose, and say which and why in finish.")),
            ]),
        })
    }
}
