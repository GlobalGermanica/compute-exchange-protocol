"""Experimental Linux-only process guard. Fail closed if filter installation fails.
No claim of a complete sandbox: filesystem isolation is not supplied here.
"""
import ctypes as C
import errno
import os
import platform
import sys

# No inherited network descriptors (subprocess default close_fds); stdin/out/err are pipes.
# Block socket creation, io_uring (alternate syscall path), and selected risky APIs.
DENIED = ('socket','socketpair','connect','bind','listen','accept','accept4',
          'sendto','sendmsg','sendmmsg','recvfrom','recvmsg','recvmmsg',
          'io_uring_setup','io_uring_enter','io_uring_register','ptrace',
          'process_vm_readv','process_vm_writev','bpf','mount','umount2',
          'unshare','setns','userfaultfd','open_by_handle_at','pidfd_getfd',
          'kill','tkill','pidfd_send_signal','rt_sigqueueinfo','rt_tgsigqueueinfo','fork','vfork')

class ArgCmp(C.Structure):
    _fields_=[('arg',C.c_uint),('op',C.c_int),('datum_a',C.c_uint64),('datum_b',C.c_uint64)]


def install():
    if not sys.platform.startswith('linux'): raise RuntimeError('Linux required')
    # clone's flags are argument 0 on these ABIs. Refuse to guess on others.
    if platform.machine().lower() not in ('x86_64','amd64','aarch64','arm64'):
        raise RuntimeError('Strict process guard requires x86-64 or AArch64 Linux')
    lib=C.CDLL('libseccomp.so.2',use_errno=True)
    lib.seccomp_init.argtypes=[C.c_uint32];lib.seccomp_init.restype=C.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes=[C.c_char_p];lib.seccomp_syscall_resolve_name.restype=C.c_int
    lib.seccomp_rule_add.argtypes=[C.c_void_p,C.c_uint32,C.c_int,C.c_uint];lib.seccomp_rule_add.restype=C.c_int
    lib.seccomp_rule_add_array.argtypes=[C.c_void_p,C.c_uint32,C.c_int,C.c_uint,C.POINTER(ArgCmp)];lib.seccomp_rule_add_array.restype=C.c_int
    lib.seccomp_load.argtypes=[C.c_void_p];lib.seccomp_load.restype=C.c_int
    lib.seccomp_release.argtypes=[C.c_void_p];lib.seccomp_release.restype=None
    libc=C.CDLL(None,use_errno=True);libc.prctl.argtypes=[C.c_int,C.c_ulong,C.c_ulong,C.c_ulong,C.c_ulong];libc.prctl.restype=C.c_int
    if libc.prctl(38,1,0,0,0)!=0:raise OSError(C.get_errno(),'PR_SET_NO_NEW_PRIVS')
    ctx=lib.seccomp_init(0x7fff0000)
    if not ctx:raise RuntimeError('seccomp_init failed')
    try:
        for name in DENIED:
            n=lib.seccomp_syscall_resolve_name(name.encode())
            # Some architectures lack particular syscalls. Socket must be resolvable.
            if n==-1:
                if name=='socket':raise RuntimeError('socket syscall unavailable')
                continue
            rc=lib.seccomp_rule_add(ctx,0x00050000|errno.EPERM,n,0)
            if rc<0:raise OSError(-rc,'seccomp_rule_add '+name)
        # Node/V8 needs threads, not additional processes. Deny clone when
        # CLONE_THREAD is absent, and return ENOSYS for clone3 so glibc uses
        # the inspectable clone flags instead of an opaque user pointer.
        clone=lib.seccomp_syscall_resolve_name(b'clone')
        if clone==-1:raise RuntimeError('clone syscall unavailable')
        cmp=ArgCmp(0,7,0x10000,0)  # SCMP_CMP_MASKED_EQ, CLONE_THREAD
        rc=lib.seccomp_rule_add_array(ctx,0x00050000|errno.EPERM,clone,1,C.byref(cmp))
        if rc<0:raise OSError(-rc,'seccomp_rule_add clone')
        clone3=lib.seccomp_syscall_resolve_name(b'clone3')
        if clone3!=-1:
            rc=lib.seccomp_rule_add(ctx,0x00050000|errno.ENOSYS,clone3,0)
            if rc<0:raise OSError(-rc,'seccomp_rule_add clone3')
        rc=lib.seccomp_load(ctx)
        if rc<0:raise OSError(-rc,'seccomp_load')
    finally:lib.seccomp_release(ctx)

if __name__=='__main__':
    try:
        install()
        if sys.argv[1:]==['--probe']:
            import socket
            try:s=socket.socket();s.close()
            except PermissionError:pass
            else:raise RuntimeError('socket denial probe failed')
            try:pid=os.fork()
            except PermissionError:sys.exit(0)
            else:
                if pid==0:os._exit(0)
                os.waitpid(pid,0)
                raise RuntimeError('process creation denial probe failed')
        if len(sys.argv)<2:raise ValueError('Missing command')
        os.execv(sys.argv[1],sys.argv[1:])
    except Exception as e:
        print('CXP guard:',e,file=sys.stderr);sys.exit(125)
