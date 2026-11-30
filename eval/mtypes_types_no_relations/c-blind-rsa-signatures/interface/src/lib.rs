#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct BigNum { _opaque: () }
pub struct BnCtx { _opaque: () }
pub struct BnMontCtx { _opaque: () }
pub struct EvpPkey { _opaque: () }
pub struct BrsaBlindMessage {
    pub blind_message: Option<Vec<u8>>,
    pub blind_message_len: usize,
}
pub struct BrsaBlindSignature {
    pub blind_sig: Option<Vec<u8>>,
    pub blind_sig_len: usize,
}
pub struct BrsaBlindingSecret {
    pub secret: Option<Vec<u8>>,
    pub secret_len: usize,
}
pub struct BrsaContext {
    pub evp_md: &'static EvpMd,
    pub salt_len: usize,
}
pub struct BrsaMessageRandomizer {
    pub noise: [u8; 32],
}
pub struct BrsaPublicKey {
    pub evp_pkey: Option<Box<EvpPkey>>,
    pub mont_ctx: Option<Box<BnMontCtx>>,
}
pub struct BrsaSecretKey {
    pub evp_pkey: Option<Box<EvpPkey>>,
}
pub struct BrsaSerializedKey {
    pub bytes: Option<Vec<u8>>,
    pub bytes_len: usize,
}
pub struct BrsaSignature {
    pub sig: Option<Vec<u8>>,
    pub sig_len: usize,
}
pub struct EvpMd {
    pub sa_md_id: i32,
    pub sa_size: i32,
}
pub fn EVP_sha256() -> &'static EvpMd { unimplemented!() }
pub fn EVP_sha384() -> &'static EvpMd { unimplemented!() }
pub fn EVP_sha512() -> &'static EvpMd { unimplemented!() }
pub fn EVP_MD_get_size(md: &EvpMd) -> i32 { unimplemented!() }
pub fn CRYPTO_malloc(num: usize, file: Option<&std::ffi::CStr>, line: i32) -> Option<Vec<u8>> { unimplemented!() }
pub fn CRYPTO_free(ptr: Option<Vec<u8>>, file: Option<&std::ffi::CStr>, line: i32) { unimplemented!() }
pub fn CRYPTO_clear_free(ptr: Option<Vec<u8>>, num: usize, file: Option<&std::ffi::CStr>, line: i32) { unimplemented!() }
pub fn _rsa_bits(evp_pkey: Option<&EvpPkey>) -> i32 { unimplemented!() }
pub fn _rsa_size(evp_pkey: Option<&EvpPkey>) -> usize { unimplemented!() }
pub fn _rsa_n(evp_pkey: Option<&EvpPkey>) -> Option<Box<BigNum>> { unimplemented!() }
pub fn _rsa_e(evp_pkey: Option<&EvpPkey>) -> Option<Box<BigNum>> { unimplemented!() }
pub fn new_mont_domain(n: &BigNum) -> Option<Box<BnMontCtx>> { unimplemented!() }
pub fn brsa_context_init_default(context: &mut BrsaContext) { unimplemented!() }
pub fn brsa_context_init_deterministic(context: &mut BrsaContext) { unimplemented!() }
pub fn brsa_context_init_custom(context: &mut BrsaContext, hash_function: i32, salt_len: usize) -> i32 { unimplemented!() }
pub fn brsa_publickey_recover(pk: &mut BrsaPublicKey, sk: &BrsaSecretKey) -> i32 { unimplemented!() }
pub fn brsa_keypair_generate(sk: &mut BrsaSecretKey, pk: Option<&mut BrsaPublicKey>, modulus_bits: i32) -> i32 { unimplemented!() }
pub fn brsa_secretkey_import(sk: &mut BrsaSecretKey, der: &[u8], der_len: usize) -> i32 { unimplemented!() }
pub fn brsa_secretkey_export(serialized: &mut BrsaSerializedKey, sk: &BrsaSecretKey) -> i32 { unimplemented!() }
pub fn _rsa_parameters_check(evp_pkey: Option<&EvpPkey>) -> i32 { unimplemented!() }
pub fn brsa_publickey_import(pk: &mut BrsaPublicKey, der: Option<&[u8]>, der_len: usize) -> i32 { unimplemented!() }
pub fn brsa_publickey_export(serialized: &mut BrsaSerializedKey, pk: &BrsaPublicKey) -> i32 { unimplemented!() }
pub fn brsa_secretkey_deinit(sk: &mut BrsaSecretKey) { unimplemented!() }
pub fn brsa_publickey_deinit(pk: &mut BrsaPublicKey) { unimplemented!() }
pub fn brsa_serializedkey_deinit(serialized: &mut BrsaSerializedKey) { unimplemented!() }
pub fn brsa_blind_message_deinit(blind_message: &mut BrsaBlindMessage) { unimplemented!() }
pub fn brsa_blind_message_init(blind_message: &mut BrsaBlindMessage, modulus_bytes: usize) -> i32 { unimplemented!() }
pub fn brsa_blinding_secret_deinit(secret: &mut BrsaBlindingSecret) { unimplemented!() }
pub fn brsa_blinding_secret_init(secret: &mut BrsaBlindingSecret, modulus_bytes: usize) -> i32 { unimplemented!() }
pub fn brsa_blind_signature_deinit(blind_sig: &mut BrsaBlindSignature) { unimplemented!() }
pub fn brsa_blind_signature_init(blind_sig: &mut BrsaBlindSignature, blind_sig_len: usize) -> i32 { unimplemented!() }
pub fn brsa_signature_deinit(sig: &mut BrsaSignature) { unimplemented!() }
pub fn brsa_signature_init(sig: &mut BrsaSignature, sig_len: usize) -> i32 { unimplemented!() }
pub fn _hash(evp_md: &EvpMd, prefix: Option<&BrsaMessageRandomizer>, msg_hash: &mut [u8], msg_hash_len: usize, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn _blind(blind_message: &mut BrsaBlindMessage, secret_: &mut BrsaBlindingSecret, pk: &mut BrsaPublicKey, bn_ctx: &mut BnCtx, padded: &[u8], padded_len: usize) -> i32 { unimplemented!() }
pub fn _check_canonical(sk: &BrsaSecretKey, blind_message: &BrsaBlindMessage) -> i32 { unimplemented!() }
pub fn brsa_blind(context: &BrsaContext, blind_message: &mut BrsaBlindMessage, secret: &mut BrsaBlindingSecret, msg_randomizer: Option<&mut BrsaMessageRandomizer>, pk: &mut BrsaPublicKey, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn brsa_blind_message_generate(context: &BrsaContext, blind_message: &mut BrsaBlindMessage, msg: &mut [u8], msg_len: usize, secret: &mut BrsaBlindingSecret, pk: &mut BrsaPublicKey) -> i32 { unimplemented!() }
pub fn brsa_blind_sign(context: &BrsaContext, blind_sig: &mut BrsaBlindSignature, sk: &mut BrsaSecretKey, blind_message: &BrsaBlindMessage) -> i32 { unimplemented!() }
pub fn rsassa_pss_verify(context: &BrsaContext, sig: &BrsaSignature, pk: &mut BrsaPublicKey, msg_randomizer: Option<&BrsaMessageRandomizer>, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn _finalize(context: &BrsaContext, sig: &mut BrsaSignature, blind_sig: &BrsaBlindSignature, secret_: &BrsaBlindingSecret, msg_randomizer: Option<&BrsaMessageRandomizer>, pk: &mut BrsaPublicKey, bn_ctx: &mut BnCtx, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn brsa_finalize(context: &BrsaContext, sig: &mut BrsaSignature, blind_sig: &BrsaBlindSignature, secret: &BrsaBlindingSecret, msg_randomizer: Option<&BrsaMessageRandomizer>, pk: &mut BrsaPublicKey, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn brsa_verify(context: &BrsaContext, sig: &BrsaSignature, pk: &mut BrsaPublicKey, msg_randomizer: Option<&BrsaMessageRandomizer>, msg: &[u8], msg_len: usize) -> i32 { unimplemented!() }
pub fn brsa_publickey_export_spki(context: &BrsaContext, spki: &mut BrsaSerializedKey, pk: &BrsaPublicKey) -> i32 { unimplemented!() }
pub fn brsa_publickey_import_spki(context: &BrsaContext, pk: &mut BrsaPublicKey, spki: &[u8], spki_len: usize) -> i32 { unimplemented!() }
pub fn brsa_publickey_id(context: &BrsaContext, id: &mut [u8], id_len: usize, pk: &BrsaPublicKey) -> i32 { unimplemented!() }
pub fn malloc(n: usize) -> Option<Vec<u8>> { unimplemented!() }
pub fn free(p: Option<Vec<u8>>) { unimplemented!() }
pub fn memset<'a>(p: &'a mut [u8], c: i32, n: usize) -> &'a mut [u8] { unimplemented!() }
