// WinFsp FUSE2 bridge. All callbacks are synchronous. No write operations.
#include <windows.h>
#include <fuse/fuse.h>

typedef int (*stat_cb)(const char*, int64_t*, int64_t*);
typedef int (*read_cb)(const char*, void*, size_t, int64_t);
typedef int (*list_cb)(const char*, void*, fuse_fill_dir_t);
static stat_cb lookup;
static read_cb fetch;
static list_cb enumerate;
static struct fuse *active;
static SRWLOCK lock = SRWLOCK_INIT;
static int64_t capacity;

static int info(const char *path, struct fuse_stat *st) {
    int64_t len=0, stamp=0;
    int type=lookup(path,&len,&stamp);
    if(type<0) return type;
    memset(st,0,sizeof(*st));
    st->st_mode=type ? 0040555 : 0100444;
    st->st_nlink=1;
    st->st_size=len;
    st->st_atim.tv_sec=st->st_ctim.tv_sec=st->st_mtim.tv_sec=stamp;
    st->st_birthtim.tv_sec=stamp;
    return 0;
}
static int openfile(const char *p, struct fuse_file_info *fi) { return (fi->flags & 3) ? -EACCES : 0; }
static int readfile(const char *path, char *buf, size_t n, fuse_off_t pos, struct fuse_file_info *fi) {
    return fetch(path,buf,n,pos);
}
static int ls(const char *path, void *b, fuse_fill_dir_t fill, fuse_off_t off, struct fuse_file_info *fi) {
    return enumerate(path,b,fill);
}
static int space(const char *p, struct fuse_statvfs *s) {
    memset(s,0,sizeof(*s));
    s->f_bsize=s->f_frsize=4096;
    s->f_blocks=capacity/4096;
    s->f_namemax=255;
    return 0;
}
__declspec(dllexport) void detach(void) {
    AcquireSRWLockExclusive(&lock);
    if(active) fuse_exit(active);
    ReleaseSRWLockExclusive(&lock);
}
__declspec(dllexport) int serve(char *drive, stat_cb a, read_cb b, list_cb c, int64_t bytes) {
    char *argv[]={"ADI","-o","ro,volname=ADI,fsname=ADI,uid=-1,gid=-1",NULL};
    struct fuse_args args=FUSE_ARGS_INIT(3,argv);
    struct fuse_operations ops={0};
    lookup=a; fetch=b; enumerate=c; capacity=bytes;
    ops.open=openfile; ops.getattr=info; ops.read=readfile; ops.readdir=ls; ops.statfs=space;
    struct fuse_chan *ch=fuse_mount(drive,&args);
    if(!ch) return -1;
    struct fuse *f=fuse_new(ch,&args,&ops,sizeof(ops),NULL);
    fuse_opt_free_args(&args);
    if(!f){fuse_unmount(drive,ch);return -2;}
    AcquireSRWLockExclusive(&lock);
    active=f;
    ReleaseSRWLockExclusive(&lock);
    int rc=fuse_loop(f);
    AcquireSRWLockExclusive(&lock);
    active=NULL;
    ReleaseSRWLockExclusive(&lock);
    fuse_unmount(drive,ch);
    fuse_destroy(f);
    return rc;
}
