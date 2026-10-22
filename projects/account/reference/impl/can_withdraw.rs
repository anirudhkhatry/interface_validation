fn can_withdraw(a: &Account, amount: i32) -> bool {
    !a.frozen && within(amount, available(a))
}
