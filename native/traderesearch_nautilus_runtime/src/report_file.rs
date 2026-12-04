//! Write a report to a fresh file within its assigned byte budget.

use std::{
    fs::{File, OpenOptions},
    io::{self, Write},
};

pub(crate) struct BudgetedFile {
    file: File,
    remaining: u64,
    limit_error: &'static str,
}

impl BudgetedFile {
    pub(crate) fn create(
        path: &str,
        remaining: u64,
        limit_error: &'static str,
    ) -> io::Result<Self> {
        let file = OpenOptions::new().write(true).create_new(true).open(path)?;
        Ok(Self {
            file,
            remaining,
            limit_error,
        })
    }
}

impl Write for BudgetedFile {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() as u64 > self.remaining {
            return Err(io::Error::other(self.limit_error));
        }
        let written = self.file.write(bytes)?;
        self.remaining -= written as u64;
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}
