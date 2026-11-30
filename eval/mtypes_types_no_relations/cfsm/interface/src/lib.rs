#![allow(unused, non_snake_case, non_camel_case_types, dead_code, improper_ctypes_definitions)]
use core::ffi::*;
use std::cell::RefCell;
use std::rc::{Rc, Weak};
use std::collections::*;
pub struct CfsmCtx<'a, T> {
    pub ctxPtr: Option<&'a mut T>,
    pub onLeave: Option<fn(&mut CfsmCtx<'a, T>)>,
    pub onProcess: Option<fn(&mut CfsmCtx<'a, T>)>,
    pub onEvent: Option<fn(&mut CfsmCtx<'a, T>, i32)>,
    pub _p: core::marker::PhantomData<(&'a (), T,)>,
}
pub fn cfsm_init<'a, T>(fsm: &mut CfsmCtx<'a, T>, instanceData: Option<&'a mut T>) { unimplemented!() }
pub fn cfsm_transition<'a, T>(fsm: &mut CfsmCtx<'a, T>, enterFunc: Option<fn(&mut CfsmCtx<'a, T>)>) { unimplemented!() }
pub fn cfsm_process<'a, T>(fsm: &mut CfsmCtx<'a, T>) { unimplemented!() }
pub fn cfsm_event<'a, T>(fsm: &mut CfsmCtx<'a, T>, eventId: i32) { unimplemented!() }
