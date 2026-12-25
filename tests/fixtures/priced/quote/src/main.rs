//! `quote KIND NET`: the price, and the rate with `--rate`.

mod show;

fn main() {
    let words: Vec<String> = std::env::args().skip(1).collect();
    match words.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["--rate", kind] => show::rate(kind),
        [kind, net] => show::price(kind, net.parse().expect("a number")),
        _ => std::process::exit(2),
    }
}
