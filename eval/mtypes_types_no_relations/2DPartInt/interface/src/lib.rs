#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct Config { _opaque: () }
pub struct Contact {
    pub p1_idx: usize,
    pub p2_idx: usize,
    pub overlap: f64,
}
pub struct Particle {
    pub x_coordinate: f64,
    pub y_coordinate: f64,
    pub radius: f64,
    pub next: Option<Rc<RefCell<Particle>>>,
    pub idx: i32,
}
pub struct ParticleProperties {
    pub mass: f64,
    pub kn: f64,
    pub ks: f64,
}
pub struct Vector {
    pub x_component: f64,
    pub y_component: f64,
}
pub fn compute_distance(p1: Rc<RefCell<Particle>>, p2: Rc<RefCell<Particle>>) -> f64 { unimplemented!() }
pub fn compute_overlap(p1: Rc<RefCell<Particle>>, p2: Rc<RefCell<Particle>>) -> f64 { unimplemented!() }
pub fn compute_acceleration(particle_index: usize, particles_properties: &[ParticleProperties], forces: &[Vector], accelerations: &mut [Vector]) { unimplemented!() }
pub fn apply_gravity(size: usize, particles_properties: &[ParticleProperties], forces: &mut [Vector]) { unimplemented!() }
pub fn collide_two_particles(dt: f64, distance: f64, p1: Rc<RefCell<Particle>>, p2: Rc<RefCell<Particle>>, velocity_p1: &Vector, velocity_p2: &Vector, properties_p2: &ParticleProperties, previous_normal: &mut f64, previous_tangent: &mut f64, force_p2: &mut Vector) { unimplemented!() }
pub fn compute_forces(dt: f64, particles_size: usize, contacts_size: usize, particles: &[Rc<RefCell<Particle>>], properties: &[ParticleProperties], contacts: &[Contact], velocities: &[Vector], normal_forces: &mut [f64], tangent_forces: &mut [f64], forces: &mut [Vector]) { unimplemented!() }
pub fn compute_velocity(dt: f64, particle_index: usize, accelerations: &[Vector], velocities: &mut [Vector]) { unimplemented!() }
pub fn compute_displacement(dt: f64, particle_index: usize, velocities: &[Vector], displacements: &mut [Vector]) { unimplemented!() }
pub fn displace_particle(particle_index: usize, displacements: &[Vector], particles: &mut [Rc<RefCell<Particle>>]) { unimplemented!() }
pub fn fix_displacement(particle_index: usize, velocities: &mut [Vector], particles: &mut [Rc<RefCell<Particle>>]) { unimplemented!() }
pub fn find_col(x: f64, x_squares: i32, square_length: f64) -> i32 { unimplemented!() }
pub fn find_row(y: f64, y_squares: i32, square_length: f64) -> i32 { unimplemented!() }
pub fn find_square(x: f64, y: f64, x_squares: i32, y_squares: i32, square_length: f64) -> i32 { unimplemented!() }
pub fn compute_contacts(grid: &[Option<Rc<RefCell<Particle>>>], x_squares: i32, y_squares: i32, square_length: f64, contacts: &mut [Contact]) -> usize { unimplemented!() }
pub fn fill_grid(num_particles: usize, x_squares: i32, y_squares: i32, square_length: f64, particles: &[Rc<RefCell<Particle>>], grid: &mut [Option<Rc<RefCell<Particle>>>], grid_lasts: &mut [Option<Rc<RefCell<Particle>>>]) { unimplemented!() }
pub fn size_triangular_matrix(n: usize) -> usize { unimplemented!() }
pub fn parse_config(filename: &str, config: &mut Config) { unimplemented!() }
pub fn ensure_output_folder(output_folder: &str) -> i32 { unimplemented!() }
pub fn write_simulation_step(num_particles: usize, particles: &[Rc<RefCell<Particle>>], folder: &str, step: usize) { unimplemented!() }
pub fn write_grid(x_squares: i32, y_squares: i32, square_length: f64, folder: &str) { unimplemented!() }
pub fn write_particles_from_grid(x_squares: i32, y_squares: i32, folder: &str, grid: &[Option<Rc<RefCell<Particle>>>], step: i32) { unimplemented!() }
pub fn initialize(config: &Config) -> usize { unimplemented!() }
