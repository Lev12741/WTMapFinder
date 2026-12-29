use std::slice;
use oozextract::Extractor;

/// src and dst must point to separate valid buffers of the lengths supplied.
#[no_mangle]
pub unsafe extern "C" fn decode(src: *const u8, len: usize, dst: *mut u8, size: usize) -> usize {
    if src.is_null() || dst.is_null() || len == 0 || size == 0 { return 0; }
    let input = slice::from_raw_parts(src, len);
    let output = slice::from_raw_parts_mut(dst, size);
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        Extractor::new().read_from_slice(input,output).unwrap_or(0)
    })).unwrap_or(0)
}
