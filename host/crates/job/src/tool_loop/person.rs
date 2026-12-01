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
        let raw = get(arguments, "question");
        let legacy_question;
        let question = text::strip(match raw.as_str() {
            Some(text) => text,
            None => {
                legacy_question = py::str_or_empty(raw);
                &legacy_question
            }
        });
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
        let chosen = pq::wait(gate, question, &options, &chat, left, &|| cancel.is_set()).await;
        self.pause_clock(monotonic() - asked, "question");
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        let answer = match &chosen {
            pq::Answer::Choice(i) => Some(options[*i].as_str()),
            pq::Answer::Text(text) => Some(text.as_str()),
            pq::Answer::Arc => None,
        };
        self.history_push(json!({"step": turn, "phase": "question", "question": text::head(question, 200), "answer": answer}));
        Ok(match (&chosen, answer) {
            (pq::Answer::Text(_), Some(answer)) => json!({
                "ok": true, "answer": answer, "written": true,
                "detail": "The person wrote this answer in their own words instead of choosing an option: follow it."
            }),
            (_, Some(answer)) => json!({"ok": true, "answer": answer}),
            (_, None) => json!({
                "ok": true, "answer": null,
                "detail": "The person left the choice to you or did not answer in time: choose, and say which and why in finish."
            }),
        })
    }
}
