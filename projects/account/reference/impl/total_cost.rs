fn total_cost(amount: i32) -> i32 {
    amount + if amount >= 1000 { 2 } else { 1 }
}
