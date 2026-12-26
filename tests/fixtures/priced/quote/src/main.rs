//! `quote KIND NET`: the price, the rate with `--rate`, and with `--open` a
//! shop that never closes.

mod show;

fn main() {
    let words: Vec<String> = std::env::args().skip(1).collect();
    match words.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["--open"] => show::open(),
        ["--rate", kind] => show::rate(kind),
        [kind, net] => show::price(kind, net.parse().expect("a number")),
        _ => std::process::exit(2),
    }
}
