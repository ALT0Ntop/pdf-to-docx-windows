#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#pragma comment(linker, "/export:DllCanUnloadNow,PRIVATE")
#pragma comment(linker, "/export:DllGetClassObject,PRIVATE")
#include <shobjidl.h>
#include <shlwapi.h>
#include <wrl.h>
#include <string>
#include <memory>

using namespace Microsoft::WRL;

static HMODULE instance;

BOOL WINAPI DllMain(HINSTANCE dll, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) instance = dll;
    return TRUE;
}

static HRESULT Launcher(std::wstring &path) {
    wchar_t name[32768];
    DWORD size = GetModuleFileNameW(instance, name, ARRAYSIZE(name));
    if (!size || size >= ARRAYSIZE(name)) return E_FAIL;
    path.assign(name, size);
    path.resize(path.find_last_of(L'\\') + 1);
    path += L"ALTON.exe";
    return S_OK;
}

class __declspec(uuid("F6BA9AE4-E891-4311-A497-362E7D053D87"))
PdfCommand final : public RuntimeClass<RuntimeClassFlags<ClassicCom>, IExplorerCommand> {
public:
    IFACEMETHODIMP GetTitle(IShellItemArray*, PWSTR* title) override {
        return SHStrDupW(L"Преобразовать в Word (ALTON)", title);
    }
    IFACEMETHODIMP GetIcon(IShellItemArray*, PWSTR* result) override {
        *result=nullptr;
        try {
            std::wstring path;
            if (FAILED(Launcher(path))) return E_FAIL;
            return SHStrDupW((path + L",0").c_str(), result);
        } catch (...) { return E_OUTOFMEMORY; }
    }
    IFACEMETHODIMP GetToolTip(IShellItemArray*, PWSTR* text) override {
        return SHStrDupW(L"Сохранить DOCX рядом с PDF",text);
    }
    IFACEMETHODIMP GetCanonicalName(GUID* id) override {
        *id=__uuidof(PdfCommand); return S_OK;
    }
    IFACEMETHODIMP GetState(IShellItemArray* items, BOOL, EXPCMDSTATE* state) override {
        DWORD count=0;
        *state=(items && SUCCEEDED(items->GetCount(&count)) && count)?ECS_ENABLED:ECS_HIDDEN;
        return S_OK;
    }
    IFACEMETHODIMP GetFlags(EXPCMDFLAGS* flags) override { *flags=ECF_DEFAULT; return S_OK; }
    IFACEMETHODIMP EnumSubCommands(IEnumExplorerCommand** result) override {
        *result=nullptr; return E_NOTIMPL;
    }
    IFACEMETHODIMP Invoke(IShellItemArray* items, IBindCtx*) override {
        try {
            std::wstring exe;
            DWORD count=0;
            if (!items || FAILED(items->GetCount(&count)) || !count) return E_INVALIDARG;
            if (FAILED(Launcher(exe))) return E_FAIL;
            std::wstring args=L"\""+exe+L"\"";
            for(DWORD i=0;i<count;i++) {
                ComPtr<IShellItem> item;
                PWSTR raw=nullptr;
                HRESULT hr=items->GetItemAt(i,&item);
                if (FAILED(hr)) return hr;
                hr=item->GetDisplayName(SIGDN_FILESYSPATH,&raw);
                if (FAILED(hr)) return hr;
                std::unique_ptr<wchar_t,decltype(&CoTaskMemFree)> path(raw,CoTaskMemFree);
                if (!raw || wcschr(raw,L'"') || _wcsicmp(PathFindExtensionW(raw),L".pdf")!=0)
                    return E_INVALIDARG;
                args+=L" \""; args+=raw; args+=L"\"";
                if (args.size()>=32767) return HRESULT_FROM_WIN32(ERROR_FILENAME_EXCED_RANGE);
            }
            STARTUPINFOW si={sizeof(si)};
            PROCESS_INFORMATION process={};
            if(!CreateProcessW(exe.c_str(),args.data(),nullptr,nullptr,FALSE,0,nullptr,
                    exe.substr(0,exe.find_last_of(L'\\')).c_str(),&si,&process))
                return HRESULT_FROM_WIN32(GetLastError());
            CloseHandle(process.hThread);
            CloseHandle(process.hProcess);
            return S_OK;
        } catch (...) { return E_OUTOFMEMORY; }
    }
};
CoCreatableClass(PdfCommand);

STDAPI DllGetClassObject(REFCLSID cls, REFIID iid, void** out) {
    return Module<InProc>::GetModule().GetClassObject(cls,iid,out);
}
STDAPI DllCanUnloadNow() {
    return Module<InProc>::GetModule().GetObjectCount() == 0 ? S_OK : S_FALSE;
}

