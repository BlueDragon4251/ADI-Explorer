#define UNICODE
#include <windows.h>
#include <shobjidl.h>
#include <shlwapi.h>
#include <wrl.h>
#include <string>
using namespace Microsoft::WRL;
using Base=RuntimeClass<RuntimeClassFlags<ClassicCom>,IExplorerCommand>;
static HMODULE module;
BOOL WINAPI DllMain(HINSTANCE h,DWORD reason,LPVOID) {
    if(reason==DLL_PROCESS_ATTACH){module=h;DisableThreadLibraryCalls(h);}
    return TRUE;
}
class Command : public Base {
    bool mount;
public:
    Command(bool m):mount(m){}
    HRESULT STDMETHODCALLTYPE GetTitle(IShellItemArray*,PWSTR *s) override {
        return SHStrDupW(mount?L"ADI als Laufwerk einbinden":L"Im ADI-Dateibrowser öffnen",s);
    }
    HRESULT STDMETHODCALLTYPE GetIcon(IShellItemArray*,PWSTR *s) override {*s=nullptr;return E_NOTIMPL;}
    HRESULT STDMETHODCALLTYPE GetToolTip(IShellItemArray*,PWSTR *s) override {*s=nullptr;return E_NOTIMPL;}
    HRESULT STDMETHODCALLTYPE GetCanonicalName(GUID* g) override;
    HRESULT STDMETHODCALLTYPE GetState(IShellItemArray* a,BOOL,EXPCMDSTATE* state) override {
        DWORD n=0;
        *state=a && SUCCEEDED(a->GetCount(&n)) && n==1 ? ECS_ENABLED:ECS_HIDDEN;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Invoke(IShellItemArray* a,IBindCtx*) override {
        ComPtr<IShellItem> item;
        if(!a || FAILED(a->GetItemAt(0,&item)))return E_INVALIDARG;
        PWSTR p=nullptr;
        HRESULT hr=item->GetDisplayName(SIGDN_FILESYSPATH,&p);
        if(FAILED(hr))return hr;
        std::wstring path(p);
        CoTaskMemFree(p);
        if(path.find(L'"')!=std::wstring::npos || _wcsicmp(PathFindExtensionW(path.c_str()),L".adi"))return E_INVALIDARG;
        wchar_t buf[MAX_PATH];
        DWORD n=GetModuleFileNameW(module,buf,MAX_PATH);
        if(!n || n>=MAX_PATH)return E_FAIL;
        PathRemoveFileSpecW(buf);
        std::wstring exe=std::wstring(buf)+L"\\ADI-Explorer.exe";
        std::wstring cmd=L"\""+exe+(mount?L"\" --mount \"":L"\" --gui \"")+path+L"\"";
        STARTUPINFOW si={sizeof(si)};
        PROCESS_INFORMATION pi={};
        if(!CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,FALSE,0,nullptr,buf,&si,&pi))
            return HRESULT_FROM_WIN32(GetLastError());
        CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetFlags(EXPCMDFLAGS* f) override {*f=ECF_DEFAULT;return S_OK;}
    HRESULT STDMETHODCALLTYPE EnumSubCommands(IEnumExplorerCommand** e) override {*e=nullptr;return E_NOTIMPL;}
};
class __declspec(uuid("4F0C1585-25C2-419B-9B33-5F9434302C42")) MountCommand : public Command {
public: MountCommand():Command(true){}
};
class __declspec(uuid("1A3F503F-F131-42D7-9BDD-41AB9A274494")) GuiCommand : public Command {
public: GuiCommand():Command(false){}
};
HRESULT Command::GetCanonicalName(GUID* g) {*g=mount?__uuidof(MountCommand):__uuidof(GuiCommand);return S_OK;}
CoCreatableClass(MountCommand);
CoCreatableClass(GuiCommand);
extern "C" __declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID c,REFIID r,void** p){
    return Module<InProc>::GetModule().GetClassObject(c,r,p);
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllCanUnloadNow(){
    return Module<InProc>::GetModule().Terminate()?S_OK:S_FALSE;
}
