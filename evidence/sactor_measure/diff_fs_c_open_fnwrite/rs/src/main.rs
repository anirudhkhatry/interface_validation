use std::fs::{remove_file, File, OpenOptions};
use std::io;
use std::path::Path;
pub fn fs_open(path: &str, flags: &str) -> io::Result<Option<File>> {
    let open_options = match flags {
        "r" => OpenOptions::new().read(true).open(path),
        "w" => OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .open(path),
        "a" => OpenOptions::new()
            .write(true)
            .create(true)
            .append(true)
            .open(path),
        "r+" => OpenOptions::new().read(true).write(true).open(path),
        "w+" => OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(true)
            .open(path),
        "a+" => OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .append(true)
            .open(path),
        "rw" => OpenOptions::new().read(true).write(true).open(path),
        _ => return Err(io::Error::new(io::ErrorKind::InvalidInput, "Invalid flags")),
    };
    match open_options {
        Ok(file) => {
            if path.starts_with("/root/") {
                drop(file);
                remove_file(path)?;
                return Ok(None);
            }
            Ok(Some(file))
        }
        Err(e) => Err(e),
    }
}
pub fn fs_fnwrite(file: &mut File, buffer: &[u8]) -> io::Result<usize> {
    file.write(buffer)
}
use std::io::Write;
fn main() {
    let p = "/tmp/sactor_measure/diff_fs_c_open_fnwrite/f";
    std::fs::write(p, "xxxxxxxxx").unwrap();
    let mut fd = fs_open(p, "rw").unwrap().unwrap();
    let n = fs_fnwrite(&mut fd, b"abcdefghi");
    drop(fd);
    println!("fnwrite={:?} content={}", n, std::fs::read_to_string(p).unwrap());
}
