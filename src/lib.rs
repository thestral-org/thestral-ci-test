pub fn increment(x: i64) -> i64 { x + 1 }
#[test] fn worker() { assert_eq!(increment(0), 1); }
