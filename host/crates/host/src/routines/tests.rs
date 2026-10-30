use super::schedule::{civil, parse, Rome, Schedule, Zone};
use super::*;
use serde_json::json;
use std::sync::{Arc, Mutex};

/// Local wall time in Rome → UTC seconds (the test zone, the same rules the Mac uses here).
fn rome(y: i64, mo: u32, d: u32, h: u32, mi: u32) -> i64 {
    Rome.to_utc(civil::days(y, mo, d), h * 60 + mi)
}

fn local(t: i64) -> String {
    let (days, minute) = Rome.to_local(t);
    let (y, mo, d) = civil::date(days);
    format!("{y:04}-{mo:02}-{d:02} {:02}:{:02}", minute / 60, minute % 60)
}

// ---- parsing, without a model ----

#[test]
fn italian_and_english_phrases_parse_to_the_same_schedules() {
    let daily = Schedule::Daily { minute: 9 * 60 };
    for text in ["ogni giorno alle 9", "tutti i giorni alle 09:00", "Ogni giorno alle 9.00", "daily at 9:00", "every day at 9"] {
        assert_eq!(parse(text), Ok(daily.clone()), "{text}");
    }
    let weekdays = Schedule::Weekdays { minute: 8 * 60 + 15 };
    for text in ["nei giorni feriali alle 8:15", "dal lunedì al venerdì alle 8:15", "giorni lavorativi alle 8:15", "weekdays at 8:15"] {
        assert_eq!(parse(text), Ok(weekdays.clone()), "{text}");
    }
    let monday = Schedule::Weekly { weekday: 0, minute: 10 * 60 };
    for text in ["ogni lunedì alle 10", "il lunedi alle 10:00", "every monday at 10"] {
        assert_eq!(parse(text), Ok(monday.clone()), "{text}");
    }
    assert_eq!(parse("ogni domenica alle 18:30"), Ok(Schedule::Weekly { weekday: 6, minute: 18 * 60 + 30 }));
    assert_eq!(parse("ogni 3 ore"), Ok(Schedule::EveryHours { hours: 3 }));
    assert_eq!(parse("ogni ora"), Ok(Schedule::EveryHours { hours: 1 }));
    assert_eq!(parse("every 6 hours"), Ok(Schedule::EveryHours { hours: 6 }));
}

#[test]
fn unclear_or_impossible_phrases_are_refused_with_a_reason() {
    for text in ["", "quando ti pare", "ogni giorno", "ogni giorno alle 25", "alle 9:61", "ogni 0 ore", "ogni 200 ore", "ogni martedì"] {
        assert!(parse(text).is_err(), "{text}");
    }
}

#[test]
fn schedules_round_trip_as_json_and_describe_themselves_in_italian() {
    for (schedule, text) in [
        (Schedule::Daily { minute: 9 * 60 }, "Ogni giorno alle 09:00"),
        (Schedule::Weekdays { minute: 8 * 60 + 5 }, "Dal lunedì al venerdì alle 08:05"),
        (Schedule::Weekly { weekday: 4, minute: 18 * 60 }, "Ogni venerdì alle 18:00"),
        (Schedule::EveryHours { hours: 1 }, "Ogni ora"),
        (Schedule::EveryHours { hours: 4 }, "Ogni 4 ore"),
    ] {
        assert_eq!(schedule.describe(), text);
        assert_eq!(Schedule::from_json(&schedule.to_json()), Ok(schedule));
    }
    assert!(Schedule::from_json(&json!({"kind": "weekly", "weekday": 7, "time": "10:00"})).is_err());
    assert!(Schedule::from_json(&json!({"kind": "daily", "time": "9"})).is_err());
}

// ---- next run ----

#[test]
fn daily_runs_today_if_still_ahead_otherwise_tomorrow() {
    let s = Schedule::Daily { minute: 9 * 60 };
    assert_eq!(local(s.next_after(rome(2026, 10, 30, 8, 0), 0, &Rome)), "2026-10-30 09:00");
    assert_eq!(local(s.next_after(rome(2026, 10, 30, 9, 0), 0, &Rome)), "2026-10-31 09:00");
}

#[test]
fn local_time_holds_across_the_rome_dst_changes() {
    let s = Schedule::Daily { minute: 9 * 60 };
    // Autumn 2026: clocks go back on Sunday 25 October; 09:00 stays 09:00 local (08:00 UTC after).
    let before = s.next_after(rome(2026, 10, 24, 10, 0), 0, &Rome);
    assert_eq!(local(before), "2026-10-25 09:00");
    assert_eq!(before - rome(2026, 10, 24, 9, 0), 25 * 3600);
    // Spring 2027: Sunday 28 March, 02:00 → 03:00.
    let spring = s.next_after(rome(2027, 3, 27, 10, 0), 0, &Rome);
    assert_eq!(local(spring), "2027-03-28 09:00");
    assert_eq!(spring - rome(2027, 3, 27, 9, 0), 23 * 3600);
    // A time that does not exist that night runs at the first minute that does.
    let gap = Schedule::Daily { minute: 2 * 60 + 30 };
    assert_eq!(local(gap.next_after(rome(2027, 3, 27, 12, 0), 0, &Rome)), "2027-03-28 03:30");
    // A time that happens twice runs once, at the first.
    let twice = Schedule::Daily { minute: 2 * 60 + 30 };
    let first = twice.next_after(rome(2026, 10, 24, 12, 0), 0, &Rome);
    assert_eq!(local(first), "2026-10-25 02:30");
    assert_eq!(local(twice.next_after(first, 0, &Rome)), "2026-10-26 02:30");
}

#[test]
fn ends_of_months_and_years_roll_over() {
    let s = Schedule::Daily { minute: 23 * 60 + 30 };
    assert_eq!(local(s.next_after(rome(2026, 10, 31, 23, 45), 0, &Rome)), "2026-11-01 23:30");
    assert_eq!(local(s.next_after(rome(2026, 12, 31, 23, 45), 0, &Rome)), "2027-01-01 23:30");
    assert_eq!(local(s.next_after(rome(2028, 2, 28, 23, 45), 0, &Rome)), "2028-02-29 23:30");
    assert_eq!(local(s.next_after(rome(2027, 2, 28, 23, 45), 0, &Rome)), "2027-03-01 23:30");
}

#[test]
fn weekdays_skip_the_weekend_and_weekly_finds_its_day() {
    let s = Schedule::Weekdays { minute: 8 * 60 };
    // Friday 30 October 2026 after 8:00 → Monday 2 November.
    assert_eq!(local(s.next_after(rome(2026, 10, 30, 9, 0), 0, &Rome)), "2026-11-02 08:00");
    assert_eq!(local(s.next_after(rome(2026, 10, 31, 7, 0), 0, &Rome)), "2026-11-02 08:00");
    assert_eq!(local(s.next_after(rome(2026, 11, 2, 7, 0), 0, &Rome)), "2026-11-02 08:00");
    let friday = Schedule::Weekly { weekday: 4, minute: 18 * 60 };
    assert_eq!(local(friday.next_after(rome(2026, 10, 30, 17, 0), 0, &Rome)), "2026-10-30 18:00");
    assert_eq!(local(friday.next_after(rome(2026, 10, 30, 18, 0), 0, &Rome)), "2026-11-06 18:00");
}

#[test]
fn every_n_hours_counts_real_hours_from_its_anchor() {
    let s = Schedule::EveryHours { hours: 3 };
    let anchor = rome(2026, 10, 25, 0, 0);
    // Real hours: across the autumn change local clocks show 00, 02 (first), 04... in UTC steps of 3 h.
    let next = s.next_after(anchor, anchor, &Rome);
    assert_eq!(next - anchor, 3 * 3600);
    let far = s.next_after(anchor + 10 * 3600 + 1, anchor, &Rome);
    assert_eq!(far - anchor, 12 * 3600);
}

#[test]
fn the_rome_rules_match_this_macs_zone_when_it_is_rome() {
    if std::fs::read_link("/etc/localtime").map(|p| !p.ends_with("Europe/Rome")).unwrap_or(true) {
        eprintln!("SKIPPED: this Mac's zone is not Europe/Rome");
        return;
    }
    let mut t = rome(2026, 1, 1, 0, 0);
    while t < rome(2028, 1, 1, 0, 0) {
        assert_eq!(schedule::System.to_local(t), Rome.to_local(t), "{t}");
        t += 1800 + 7;
    }
}

// ---- scheduler: fake clock, fake runner ----

#[derive(Default)]
struct Fake {
    busy: Mutex<bool>,
    started: Mutex<Vec<(String, bool)>>,
}

impl Runner for Arc<Fake> {
    fn busy(&self) -> bool {
        *self.busy.lock().unwrap()
    }
    fn start(&self, routine: &Routine, late: bool) -> Result<String, String> {
        self.started.lock().unwrap().push((routine.name.clone(), late));
        *self.busy.lock().unwrap() = true;
        Ok(format!("sess-{}", routine.id))
    }
}

fn routine(id: &str, schedule: Schedule, created: i64) -> Routine {
    Routine::new(id.into(), format!("r-{id}"), "controlla i test".into(), "progetto-1".into(), schedule, created, &Rome)
}

fn names(fake: &Fake) -> Vec<(String, bool)> {
    fake.started.lock().unwrap().clone()
}

#[test]
fn a_due_routine_starts_once_and_its_next_run_moves_on() {
    let fake = Arc::new(Fake::default());
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let created = rome(2026, 10, 30, 8, 0);
    let mut routines = vec![routine("a", Schedule::Daily { minute: 9 * 60 }, created)];
    assert_eq!(routines[0].next_run, Some(rome(2026, 10, 30, 9, 0)));
    scheduler.tick(&mut routines, rome(2026, 10, 30, 8, 59));
    assert!(names(&fake).is_empty());
    scheduler.tick(&mut routines, rome(2026, 10, 30, 9, 0) + 20);
    assert_eq!(names(&fake), [("r-a".to_string(), false)]);
    assert_eq!(routines[0].next_run, Some(rome(2026, 10, 31, 9, 0)));
    assert_eq!(routines[0].last_run.as_ref().unwrap().session.as_deref(), Some("sess-a"));
    assert_eq!(routines[0].last_run.as_ref().unwrap().outcome, Outcome::Running);
    scheduler.tick(&mut routines, rome(2026, 10, 30, 9, 5));
    assert_eq!(names(&fake).len(), 1, "never twice for one due time");
}

#[test]
fn missed_runs_while_asleep_run_once_late_without_piling_up() {
    let fake = Arc::new(Fake::default());
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let mut routines = vec![routine("a", Schedule::EveryHours { hours: 1 }, rome(2026, 10, 30, 8, 0))];
    // The Mac slept from 8:00 to 14:10: five due times passed.
    scheduler.tick(&mut routines, rome(2026, 10, 30, 14, 10));
    assert_eq!(names(&fake), [("r-a".to_string(), true)]);
    let last = routines[0].last_run.clone().unwrap();
    assert!(last.late);
    assert_eq!(last.due, rome(2026, 10, 30, 14, 0), "the most recent missed time, not the first");
    assert_eq!(routines[0].next_run, Some(rome(2026, 10, 30, 15, 0)));
    assert_eq!(routines[0].history.len(), 1);
}

#[test]
fn runs_wait_behind_a_running_job_and_go_one_at_a_time() {
    let fake = Arc::new(Fake::default());
    *fake.busy.lock().unwrap() = true;
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let created = rome(2026, 10, 30, 8, 0);
    let mut routines = vec![
        routine("a", Schedule::Daily { minute: 9 * 60 }, created),
        routine("b", Schedule::Daily { minute: 9 * 60 }, created),
    ];
    let nine = rome(2026, 10, 30, 9, 0);
    scheduler.tick(&mut routines, nine);
    assert!(names(&fake).is_empty(), "a job is running: wait");
    assert_eq!(Scheduler::<Arc<Fake>, Rome>::queued(&routines), ["a", "b"]);
    assert_eq!(routines[0].next_run, Some(rome(2026, 10, 31, 9, 0)), "queued, not due again");
    *fake.busy.lock().unwrap() = false;
    scheduler.tick(&mut routines, nine + 600);
    assert_eq!(names(&fake), [("r-a".to_string(), true)], "ten minutes behind the job: late");
    scheduler.tick(&mut routines, nine + 700);
    assert_eq!(names(&fake).len(), 1, "b waits for a's run");
    *fake.busy.lock().unwrap() = false;
    scheduler.tick(&mut routines, nine + 800);
    assert_eq!(names(&fake)[1].0, "r-b");
    assert!(Scheduler::<Arc<Fake>, Rome>::queued(&routines).is_empty());
}

#[test]
fn a_paused_routine_never_runs_and_resumes_from_now() {
    let fake = Arc::new(Fake::default());
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let mut routines = vec![routine("a", Schedule::Daily { minute: 9 * 60 }, rome(2026, 10, 30, 8, 0))];
    routines[0].pause();
    assert_eq!(routines[0].next_run, None);
    scheduler.tick(&mut routines, rome(2026, 11, 2, 12, 0));
    assert!(names(&fake).is_empty());
    routines[0].resume(rome(2026, 11, 2, 12, 0), &Rome);
    assert_eq!(routines[0].next_run, Some(rome(2026, 11, 3, 9, 0)), "no catch-up for paused days");
    scheduler.tick(&mut routines, rome(2026, 11, 2, 12, 1));
    assert!(names(&fake).is_empty());
}

#[test]
fn run_now_queues_even_a_paused_routine_and_keeps_its_schedule() {
    let fake = Arc::new(Fake::default());
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let mut routines = vec![routine("a", Schedule::Daily { minute: 9 * 60 }, rome(2026, 10, 30, 8, 0))];
    let next = routines[0].next_run;
    routines[0].pause();
    routines[0].queue_now(rome(2026, 10, 30, 8, 20));
    routines[0].queue_now(rome(2026, 10, 30, 8, 25));
    scheduler.tick(&mut routines, rome(2026, 10, 30, 8, 30));
    assert_eq!(names(&fake), [("r-a".to_string(), false)], "asked twice, queued once");
    assert_eq!(routines[0].next_run, None, "still paused");
    assert!(routines[0].last_run.as_ref().unwrap().manual);
    assert_eq!(routines[0].last_run.as_ref().unwrap().due, rome(2026, 10, 30, 8, 20));
    let _ = next;
}

#[test]
fn outcomes_finish_the_run_and_history_stays_short() {
    let fake = Arc::new(Fake::default());
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let mut routines = vec![routine("a", Schedule::EveryHours { hours: 1 }, rome(2026, 10, 30, 0, 0))];
    let mut t = rome(2026, 10, 30, 1, 0);
    for _ in 0..(HISTORY + 5) {
        scheduler.tick(&mut routines, t);
        *fake.busy.lock().unwrap() = false;
        assert!(routines[0].finish("sess-a", Outcome::Verified, t + 60));
        t += 3600;
    }
    assert_eq!(routines[0].history.len(), HISTORY);
    assert_eq!(routines[0].last_run.as_ref().unwrap().outcome, Outcome::Verified);
    assert!(!routines[0].finish("sess-unknown", Outcome::Failed, t), "only the run's own session");
}

#[test]
fn a_start_that_fails_is_recorded_and_not_retried_in_a_loop() {
    struct Refuses;
    impl Runner for Refuses {
        fn busy(&self) -> bool {
            false
        }
        fn start(&self, _: &Routine, _: bool) -> Result<String, String> {
            Err("project_missing".into())
        }
    }
    let mut scheduler = Scheduler::new(Refuses, Rome);
    let mut routines = vec![routine("a", Schedule::Daily { minute: 9 * 60 }, rome(2026, 10, 30, 8, 0))];
    scheduler.tick(&mut routines, rome(2026, 10, 30, 9, 0));
    let last = routines[0].last_run.clone().unwrap();
    assert_eq!(last.outcome, Outcome::NotStarted);
    assert_eq!(last.detail.as_deref(), Some("project_missing"));
    assert!(Scheduler::<Arc<Fake>, Rome>::queued(&routines).is_empty());
    assert_eq!(routines[0].next_run, Some(rome(2026, 10, 31, 9, 0)));
}

// ---- store ----

#[test]
fn routines_are_stored_per_project_and_survive_a_restart() {
    let dir = std::env::temp_dir().join(format!("earendel-routines-{}-{}", std::process::id(), line!()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join(".earendel")).unwrap();
    let mut routines = vec![routine("a", Schedule::Weekdays { minute: 8 * 60 }, rome(2026, 10, 30, 7, 0))];
    routines[0].queue_now(rome(2026, 10, 30, 7, 30));
    store::save(&dir, &routines).unwrap();
    let text = std::fs::read_to_string(dir.join(store::FILE)).unwrap();
    assert!(text.contains("\"format\": 1"), "{text}");
    assert_eq!(store::load(&dir).unwrap(), routines);
    assert_eq!(store::load(&dir.join("missing")).unwrap(), vec![]);
    std::fs::write(dir.join(store::FILE), "{not json").unwrap();
    assert!(store::load(&dir).is_err(), "a damaged file is reported, never silently replaced");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn a_queued_run_survives_a_restart_and_starts_once() {
    let fake = Arc::new(Fake::default());
    *fake.busy.lock().unwrap() = true;
    let mut scheduler = Scheduler::new(fake.clone(), Rome);
    let mut routines = vec![routine("a", Schedule::Daily { minute: 9 * 60 }, rome(2026, 10, 30, 8, 0))];
    scheduler.tick(&mut routines, rome(2026, 10, 30, 9, 0));
    // The app quits while a job runs: the saved routine still holds its waiting run.
    let saved: Vec<Routine> = routines.iter().map(|r| Routine::from_json(&r.to_json()).unwrap()).collect();
    assert_eq!(saved[0].pending.map(|p| p.due), Some(rome(2026, 10, 30, 9, 0)));
    let fresh = Arc::new(Fake::default());
    let mut restarted = Scheduler::new(fresh.clone(), Rome);
    let mut routines = saved;
    restarted.tick(&mut routines, rome(2026, 10, 30, 11, 0));
    assert_eq!(names(&fresh), [("r-a".to_string(), true)]);
    *fresh.busy.lock().unwrap() = false;
    restarted.tick(&mut routines, rome(2026, 10, 30, 11, 1));
    assert_eq!(names(&fresh).len(), 1);
}
