#![forbid(unsafe_code)]

// Compiled as both main.rs and lib.rs by scripts/check-lints.py.
const VALUE: Option<u8> = Some(1);
pub const UNWRAPPED: u8 = VALUE.unwrap();
pub const EXPECTED: u8 = VALUE.expect("value");

pub fn main() {
    let arg = std::env::args().next();
    let _ = arg.as_ref().unwrap();
    let _ = arg.expect("argument");
    panic!("fixture");
}
