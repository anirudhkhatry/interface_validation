#![allow(non_snake_case, dead_code)]
#[derive(Clone, Debug)]
pub struct Matrix {
    pub rows: i32,
    pub cols: i32,
    pub data: Vec<f64>,
}
#[derive(Clone, Debug)]
pub struct Vector {
    pub cols: i32,
    pub data: Vec<f64>,
}
pub fn addVectors(v: &Vector, w: &Vector) -> Option<Vector> {
    assert(assertVector(v));
    assert(assertVector(w));
    assert(v.cols == w.cols);
    let mut sum = null_vector(v.cols)?;
    for i in 0..v.cols as usize {
        sum.data[i] = v.data[i] + w.data[i];
    }
    Some(sum)
}
pub fn assert_matrix(m: &Matrix) -> bool {
    assert!(!m.data.is_empty());
    true
}
pub fn assert(condition: bool) {
    if !condition {
        println!("Assertion failed.");
        print_call_stack();
        std::process::exit(1);
    }
}
pub fn assertVector(v: &Vector) -> bool {
    if v.data.is_empty() {
        assert(false);
    }
    true
}
pub fn delete_matrix(matrix: Option<Matrix>) {
    if let Some(mut m) = matrix {
        m.data.clear();
    }
}
pub fn delete_vector(v: Option<Box<Vector>>) {
    if let Some(mut vector) = v {
        vector.data.clear();
    }
}
pub fn dotProduct(v: &Vector, w: &Vector) -> f64 {
    assert(assertVector(v) && assertVector(w) && v.cols == w.cols);
    v.data
        .iter()
        .zip(&w.data)
        .take(v.cols as usize)
        .map(|(a, b)| a * b)
        .sum()
}
pub fn exclusiveOr(a: bool, b: bool) -> bool {
    (a || b) && !(a && b)
}
pub fn fillMatrix(m: &mut Matrix, n: f64) {
    assert_matrix(m);
    for i in 0..m.rows {
        for j in 0..m.cols {
            m.data[(i * m.cols + j) as usize] = n;
        }
    }
}
pub fn fill_vector(v: &mut Vector, n: f64) {
    assertVector(v);
    for i in 0..v.cols as usize {
        v.data[i] = n;
    }
}
pub fn flattenMatrix(m: &Matrix) -> Option<Vector> {
    if !assert_matrix(m) {
        return None;
    }
    let mut flat_data = Vec::with_capacity((m.rows * m.cols) as usize);
    for i in 0..m.rows {
        for j in 0..m.cols {
            let value = m.data[(i * m.cols + j) as usize];
            flat_data.push(value);
        }
    }
    Some(Vector {
        cols: m.rows * m.cols,
        data: flat_data,
    })
}
pub fn get_matrix_element(m: &Matrix, i: i32, j: i32) -> f64 {
    if assert_matrix(m) && i >= 0 && j >= 0 && i < m.rows && j < m.cols {
        assert(true);
    } else {
        assert(false);
    }
    m.data[(i * m.cols + j) as usize]
}
pub fn get_vector_element(v: &Vector, i: i32) -> f64 {
    assert(assertVector(v) && i >= 0 && i < v.cols);
    v.data[i as usize]
}
pub fn hasSameDimensions(m: &Matrix, n: &Matrix) -> bool {
    assert(assert_matrix(m));
    assert(assert_matrix(n));
    m.rows == n.rows && m.cols == n.cols
}
pub fn hasZeroCol(m: &Matrix) -> bool {
    assert_matrix(m);
    for j in 0..m.cols {
        let mut all_zeroes = true;
        for i in 0..m.rows {
            if m.data[(i * m.cols + j) as usize] != 0.0 {
                all_zeroes = false;
                break;
            }
        }
        if all_zeroes {
            return true;
        }
    }
    false
}
pub fn has_zero_row(m: &Matrix) -> bool {
    assert_matrix(m);
    for i in 0..m.rows {
        let mut all_zeroes = true;
        for j in 0..m.cols {
            if m.data[(i * m.cols + j) as usize] != 0.0 {
                all_zeroes = false;
                break;
            }
        }
        if all_zeroes {
            return true;
        }
    }
    false
}
pub fn is_matrix_equal(m: &Matrix, n: &Matrix) -> bool {
    if assert_matrix(m) && assert_matrix(n) {
        assert(true);
    } else {
        assert(false);
    }
    if m.rows != n.rows || m.cols != n.cols {
        return false;
    }
    for i in 0..m.rows {
        for j in 0..m.cols {
            let m_index = (i * m.cols + j) as usize;
            let n_index = (i * n.cols + j) as usize;
            if m.data[m_index] != n.data[n_index] {
                return false;
            }
        }
    }
    true
}
pub fn isVectorEqual(v: &Vector, w: &Vector) -> bool {
    if assertVector(v) && assertVector(w) {
        assert(true);
    } else {
        assert(false);
    }
    if v.cols != w.cols {
        return false;
    }
    for i in 0..v.cols as usize {
        if v.data[i] != w.data[i] {
            return false;
        }
    }
    true
}
pub fn isZeroMatrix(m: &Matrix) -> bool {
    if !assert_matrix(m) {
        return false;
    }
    for i in 0..m.rows {
        for j in 0..m.cols {
            if m.data[(i * m.cols + j) as usize] != 0.0 {
                return false;
            }
        }
    }
    true
}
pub fn multiplyMatrices(m: &Matrix, n: &Matrix) -> Matrix {
    assert(assert_matrix(m));
    assert(assert_matrix(n));
    assert(m.cols == n.cols && m.rows == n.rows);
    let mut prod = nullMatrix(m.rows, m.cols);
    for j in 0..m.rows {
        for i in 0..m.cols {
            let mut val: f64 = 0.0;
            for k in 0..m.cols {
                val += m.data[(i * m.cols + k) as usize] * n.data[(k * m.cols + j) as usize];
            }
            prod.data[(i * m.cols + j) as usize] = val;
        }
    }
    prod
}
pub fn newMatrix(d: &[f64], rows: i32, cols: i32) -> Matrix {
    assert!(!d.is_empty() && rows > 0 && cols > 0 && d.len() == (rows * cols) as usize);
    let mut m = nullMatrix(rows, cols);
    let mut idx = 0;
    for i in 0..m.rows {
        for j in 0..m.cols {
            m.data[(i * m.cols + j) as usize] = d[idx];
            idx += 1;
        }
    }
    m
}
pub fn newVector(d: &[f64], cols: i32) -> Option<Vector> {
    assert(!d.is_empty() && cols > 0);
    if let Some(mut v) = null_vector(cols) {
        for (i, &value) in d.iter().enumerate().take(v.cols as usize) {
            v.data[i] = value;
        }
        Some(v)
    } else {
        None
    }
}
pub fn nullMatrix(rows: i32, cols: i32) -> Matrix {
    assert(rows > 0 && cols > 0);
    let data = vec![0.0; (rows * cols) as usize];
    Matrix { rows, cols, data }
}
pub fn null_vector(cols: i32) -> Option<Vector> {
    assert(cols > 0);
    let data = vec![0.0; cols as usize];
    Some(Vector { cols, data })
}
pub fn powMatrix(m: &Matrix, k: f64) -> Matrix {
    assert_matrix(m);
    let mut p = nullMatrix(m.rows, m.cols);
    for i in 0..m.rows as usize {
        for j in 0..m.cols as usize {
            let index = i * m.cols as usize + j;
            p.data[index] = m.data[index].powf(k);
        }
    }
    p
}
pub fn pow_vector(v: &Vector, k: f64) -> Option<Vector> {
    if !assertVector(v) {
        return None;
    }
    let mut p = null_vector(v.cols)?;
    for i in 0..v.cols as usize {
        p.data[i] = v.data[i].powf(k);
    }
    Some(p)
}
pub fn print_call_stack() {
    use std::backtrace::Backtrace;
    let backtrace = Backtrace::capture();
    println!("----------------------------- STACK TRACE ------------------------------");
    println!("{:?}", backtrace);
    println!("------------------------------------------------------------------------");
}
pub fn printMatrix(m: &Matrix, includeIndices: bool) {
    if assert_matrix(m) {
        for i in 0..m.rows {
            for j in 0..m.cols {
                if includeIndices {
                    print!("[{},{}] -> ", i, j);
                }
                let value = m.data[(i * m.cols + j) as usize];
                print!("{:8.2} ", value);
            }
            println!();
        }
    }
}
pub fn print_vector(v: &Vector, include_indices: bool) {
    if assertVector(v) {
        for (i, &value) in v.data.iter().enumerate() {
            if include_indices {
                print!("[{}] -> ", i);
            }
            print!("{:16.8} ", value);
        }
        println!();
    }
}
pub fn roundn(val: f64, n: u32) -> f64 {
    assert(n > 0);
    let x = 10.0_f64.powf(n as f64);
    (val * x).round() / x
}
pub fn scaleMatrix(m: &Matrix, s: f64) -> Matrix {
    assert_matrix(m);
    let mut scaled = nullMatrix(m.rows, m.cols);
    for i in 0..m.rows {
        for j in 0..m.cols {
            let index = (i * m.cols + j) as usize;
            scaled.data[index] = m.data[index] * s;
        }
    }
    scaled
}
pub fn scale_vector(v: &Vector, s: f64) -> Option<Vector> {
    assert(assertVector(v));
    if let Some(mut scaled) = null_vector(v.cols) {
        for i in 0..v.cols as usize {
            scaled.data[i] = v.data[i] * s;
        }
        Some(scaled)
    } else {
        None
    }
}
pub fn set_col_vector(m: &mut Matrix, j: usize, v: &Vector) {
    assert(assert_matrix(m) && assertVector(v) && j < m.cols as usize);
    for i in 0..v.cols as usize {
        m.data[i * m.cols as usize + j] = v.data[i];
    }
}
pub fn set_vector_element(v: &mut Vector, i: i32, s: f64) {
    if assertVector(v) && i >= 0 && i < v.cols {
        v.data[i as usize] = s;
    } else {
        assert(false);
    }
}
pub fn subMatrix(m: &Matrix, i: i32, j: i32) -> Matrix {
    assert(assert_matrix(m) && i >= 0 && i < m.rows && j >= 0 && j < m.cols);
    let mut sm = nullMatrix(m.rows - 1, m.cols - 1);
    let mut idx = 0;
    for row in 0..m.rows {
        for col in 0..m.cols {
            if row != i && col != j {
                sm.data[idx] = m.data[(row * m.cols + col) as usize];
                idx += 1;
            }
        }
    }
    sm
}
pub fn vectorDistance(v: &Vector, w: &Vector) -> f64 {
    assert(assertVector(v));
    assert(assertVector(w));
    assert(v.cols == w.cols);
    let mut d: f64 = 0.0;
    for i in 0..v.cols as usize {
        let diff = w.data[i] - v.data[i];
        d += diff * diff;
    }
    d.sqrt()
}
pub fn vectorMagnitude(v: &Vector) -> f64 {
    if !assertVector(v) {
        return 0.0;
    }
    let sum: f64 = v.data.iter().map(|&value| value * value).sum();
    sum.sqrt()
}
pub fn vectorSize(v: &Vector) -> i32 {
    if assertVector(v) {
        v.cols
    } else {
        0
    }
}
pub fn zeroMatrix(rows: i32, cols: i32) -> Matrix {
    let mut m = nullMatrix(rows, cols);
    fillMatrix(&mut m, 0.0);
    m
}
fn main(){
  let d=[1.,2.,3.,4.,5.,6.,7.,8.,9.];
  let mut m=newMatrix(&d,3,3);
  let f=flattenMatrix(&m).unwrap();
  println!("flat[4]={} size={} mag={:.6}",get_vector_element(&f,4),vectorSize(&f),vectorMagnitude(&f));
  let s=subMatrix(&m,1,1);
  println!("sub[1][0]={}",get_matrix_element(&s,1,0));
  let sc=scaleMatrix(&m,2.0);
  println!("scaled[2][1]={} eq={}",get_matrix_element(&sc,2,1),is_matrix_equal(&m,&sc) as i32);
  let p=multiplyMatrices(&m,&m);
  println!("prod[0][1]={}",get_matrix_element(&p,0,1));
  let z=zeroMatrix(2,2);
  println!("zero={}",isZeroMatrix(&z) as i32);
  let mut v=newVector(&d[..3],3).unwrap(); set_col_vector(&mut m,0,&v); set_vector_element(&mut v,0,9.0);
  println!("m[2][0]={} dot={} dist={:.6}",get_matrix_element(&m,2,0),dotProduct(&v,&v),vectorDistance(&v,&v));
  let e=[0.,1.,0.,1.,1.,1.]; let nz=newMatrix(&e,3,2);
  println!("hasZeroCol(3x2 [0,1;0,1;1,1])={} hasZeroRow={}",hasZeroCol(&nz) as i32,has_zero_row(&nz) as i32);
}
