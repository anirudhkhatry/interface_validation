fn process(a: &mut Account, amount: i32) -> Result<i32, i32> {
    let total = total_cost(amount);
    withdraw(a, total)?;
    Ok(a.balance)
}
