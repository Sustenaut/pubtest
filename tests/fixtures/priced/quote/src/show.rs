use tariff::{Rate, gross};

pub fn price(kind: &str, net: f64) {
    println!("{}", gross(net, kind));
}

pub fn rate(kind: &str) {
    println!("{}", Rate::of(kind));
}

pub fn open() {
    println!("open");
    loop {
        std::thread::park();
    }
}
