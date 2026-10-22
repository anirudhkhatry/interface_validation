#[derive(Clone, Debug)]
pub struct Contact {
    pub p1_idx: usize,
    pub p2_idx: usize,
    pub overlap: f64,
}
#[derive(Clone, Debug)]
pub struct ParticleProperties {
    pub mass: f64,
    pub kn: f64,
    pub ks: f64,
}
#[derive(Clone, Debug)]
pub struct Particle {
    pub x_coordinate: f64,
    pub y_coordinate: f64,
    pub radius: f64,
    pub next: Option<Box<Particle>>,
    pub idx: i32,
}
#[derive(Clone, Debug)]
pub struct Vector {
    pub x_component: f64,
    pub y_component: f64,
}
pub fn find_col(x: f64, x_squares: i32, square_length: f64) -> i32 {
    let x_left_limit = -(x_squares as f64 * square_length / 2.0);
    let diff = x_left_limit - x;
    if diff > 0.0 {
        return -2;
    }
    let col_ind = (diff.abs() / square_length).floor() as i32;
    if col_ind >= x_squares {
        return -1;
    }
    col_ind
}

pub fn find_row(y: f64, y_squares: i32, square_length: f64) -> i32 {
    let row_ind = (y / square_length).floor() as i32;
    if row_ind >= y_squares {
        return -1;
    }
    if row_ind < 0 {
        return -2;
    }
    row_ind
}

pub fn find_square(x: f64, y: f64, x_squares: i32, y_squares: i32, square_length: f64) -> i32 {
    let row_ind = find_row(y, y_squares, square_length);
    let col_ind = find_col(x, x_squares, square_length);
    if col_ind < 0 || row_ind < 0 {
        return -1;
    }
    row_ind * x_squares + col_ind
}

pub fn compute_distance(p1: &Particle, p2: &Particle) -> f64 {
    let x_diff = p1.x_coordinate - p2.x_coordinate;
    let y_diff = p1.y_coordinate - p2.y_coordinate;
    ((x_diff * x_diff) + (y_diff * y_diff)).sqrt()
}

pub fn compute_overlap(p1: &Particle, p2: &Particle) -> f64 {
    let d = p1.radius + p2.radius;
    let distance = compute_distance(p1, p2);
    d - distance
}

pub fn fill_grid(
    particles: &mut [Particle],
    x_squares: i32,
    y_squares: i32,
    square_length: f64,
    grid: &mut [Option<Box<Particle>>],
    grid_lasts: &mut [Option<Box<Particle>>],
) {
    for p in particles.iter_mut() {
        p.next = None;
        let square_ind = find_square(
            p.x_coordinate,
            p.y_coordinate,
            x_squares,
            y_squares,
            square_length,
        );
        if square_ind < 0 {
            continue;
        }
        let square_ind = square_ind as usize;
        if grid_lasts[square_ind].is_none() {
            grid[square_ind] = Some(Box::new(p.clone()));
            grid_lasts[square_ind] = Some(Box::new(p.clone()));
        } else {
            if let Some(last) = &mut grid_lasts[square_ind] {
                last.next = Some(Box::new(p.clone()));
            }
            grid_lasts[square_ind] = Some(Box::new(p.clone()));
        }
    }
}

pub fn compute_contacts(
    grid: &[Vec<Option<Box<Particle>>>],
    x_squares: i32,
    y_squares: i32,
    square_length: f64,
    contacts: &mut Vec<Contact>,
) -> usize {
    let mut k: usize = 0;
    for row in 0..y_squares {
        for col in 0..x_squares {
            if let Some(first) = &grid[row as usize][col as usize] {
                let mut p = Some(first.as_ref());
                while let Some(particle) = p {
                    let mut other = Some(first.as_ref());
                    while let Some(other_particle) = other {
                        if !std::ptr::eq(particle, other_particle) {
                            let overlap = compute_overlap(particle, other_particle);
                            if overlap > 0.0 {
                                if k < contacts.len() {
                                    contacts[k].p1_idx = particle.idx as usize;
                                    contacts[k].p2_idx = other_particle.idx as usize;
                                    contacts[k].overlap = overlap;
                                    k += 1;
                                }
                            }
                        }
                        other = other_particle.next.as_deref();
                    }
                    let left_col = find_col(
                        particle.x_coordinate - particle.radius * 2.0,
                        x_squares,
                        square_length,
                    )
                    .max(0);
                    let right_col = find_col(
                        particle.x_coordinate + particle.radius * 2.0,
                        x_squares,
                        square_length,
                    )
                    .min(x_squares - 1);
                    let bottom_row = find_row(
                        particle.y_coordinate - particle.radius * 2.0,
                        y_squares,
                        square_length,
                    )
                    .max(0);
                    let top_row = find_row(
                        particle.y_coordinate + particle.radius * 2.0,
                        y_squares,
                        square_length,
                    )
                    .min(y_squares - 1);
                    for neighbor_row in bottom_row..=top_row {
                        for neighbor_col in left_col..=right_col {
                            if neighbor_row == row && neighbor_col == col {
                                continue;
                            }
                            if let Some(neighbor_first) =
                                &grid[neighbor_row as usize][neighbor_col as usize]
                            {
                                let mut other = Some(neighbor_first.as_ref());
                                while let Some(other_particle) = other {
                                    let overlap = compute_overlap(particle, other_particle);
                                    if overlap > 0.0 {
                                        if k < contacts.len() {
                                            contacts[k].p1_idx = particle.idx as usize;
                                            contacts[k].p2_idx = other_particle.idx as usize;
                                            contacts[k].overlap = overlap;
                                            k += 1;
                                        }
                                    }
                                    other = other_particle.next.as_deref();
                                }
                            }
                        }
                    }
                    p = particle.next.as_deref();
                }
            }
        }
    }
    k
}

fn p(x: f64, y: f64, r: f64, idx: i32) -> Particle { Particle { x_coordinate: x, y_coordinate: y, radius: r, next: None, idx } }
fn run(name: &str, mut ps: Vec<Particle>, xs: i32, ys: i32, l: f64) {
    let n = (xs * ys) as usize;
    let mut grid: Vec<Option<Box<Particle>>> = vec![None; n];
    let mut lasts: Vec<Option<Box<Particle>>> = vec![None; n];
    fill_grid(&mut ps, xs, ys, l, &mut grid, &mut lasts);
    // reshape flat row-major grid into rows (non-semantic adaptation: fill_grid is flat, compute_contacts is nested)
    let rows: Vec<Vec<Option<Box<Particle>>>> = grid.chunks(xs as usize).map(|c| c.to_vec()).collect();
    let mut contacts = vec![Contact { p1_idx: 0, p2_idx: 0, overlap: 0.0 }; 64];
    let k = compute_contacts(&rows, xs, ys, l, &mut contacts);
    print!("{}: contacts={}", name, k);
    for c in &contacts[..k] { print!(" ({},{})", c.p1_idx, c.p2_idx); }
    println!();
}
fn main() {
    run("S1 boundary(-1 sentinel)", vec![p(-0.05, 1.5, 0.35, 0), p(0.6, 1.5, 0.35, 1)], 2, 3, 1.0);
    run("S2 same-square list", vec![p(-0.6, 1.5, 0.1, 0), p(-0.5, 1.5, 0.1, 1)], 4, 3, 1.0);
    run("S3 top boundary(find_row -1)", vec![p(0.0, 0.95, 0.35, 0), p(0.0, 1.6, 0.35, 1)], 3, 2, 1.0);
    println!("find_col(1.3,2,1.0)={} (C: -1 sentinel=right of grid; compute_contacts C maps -1 -> x_squares-1, Rust .min(x_squares-1) keeps -1)", find_col(1.3, 2, 1.0));
}
