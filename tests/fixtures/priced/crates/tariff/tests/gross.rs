#[test]
fn food() {
    assert_eq!(tariff::gross(10.0, "food"), 10.9);
}
