#include <windows.h>
#include <shlwapi.h>
#include <shobjidl.h>
#include <wrl.h>
#include <cstdio>
#include <string>
using Microsoft::WRL::ComPtr;
int wmain(int argc, wchar_t** argv) {
    if(argc==2 && !wcscmp(PathFindExtensionW(argv[1]),L".pdf")) {
        // Test double launched by the command in an isolated fixture directory.
        std::wstring name=std::wstring(argv[1])+L".invoked";
        if (GetFileAttributesW(argv[1])==INVALID_FILE_ATTRIBUTES) return 20;
        HANDLE f=CreateFileW(name.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,0,nullptr);
        if(f==INVALID_HANDLE_VALUE) return 21;
        CloseHandle(f);
        return 0;
    }
    if (argc!=3 || FAILED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED))) return 1;
    auto module=LoadLibraryW(argv[1]);
    if(!module) return 2;
    auto get=reinterpret_cast<decltype(&DllGetClassObject)>(GetProcAddress(module,"DllGetClassObject"));
    GUID cls{},id{};
    CLSIDFromString(L"{F6BA9AE4-E891-4311-A497-362E7D053D87}",&cls);
    ComPtr<IClassFactory> factory;
    ComPtr<IExplorerCommand> command;
    if(!get || FAILED(get(cls,IID_PPV_ARGS(&factory)))) return 3;
    if(FAILED(factory->CreateInstance(nullptr,IID_PPV_ARGS(&command)))) return 4;
    PWSTR title=nullptr;
    if(FAILED(command->GetTitle(nullptr,&title)) || !title || !wcsstr(title,L"Word")) return 5;
    CoTaskMemFree(title);
    if(FAILED(command->GetCanonicalName(&id)) || id!=cls) return 6;
    EXPCMDSTATE state;
    if(FAILED(command->GetState(nullptr,FALSE,&state)) || state!=ECS_HIDDEN) return 7;
    ComPtr<IShellItem> selection;
    ComPtr<IShellItemArray> array;
    if(FAILED(SHCreateItemFromParsingName(argv[1],nullptr,IID_PPV_ARGS(&selection))) ||
       FAILED(SHCreateShellItemArrayFromShellItem(selection.Get(),IID_PPV_ARGS(&array)))) return 8;
    if(command->Invoke(array.Get(),nullptr)!=E_INVALIDARG) return 9;
    selection.Reset(); array.Reset();
    if(FAILED(SHCreateItemFromParsingName(argv[2],nullptr,IID_PPV_ARGS(&selection))) ||
       FAILED(SHCreateShellItemArrayFromShellItem(selection.Get(),IID_PPV_ARGS(&array)))) return 10;
    if(FAILED(command->GetState(array.Get(),FALSE,&state)) || state!=ECS_ENABLED) return 11;
    if(FAILED(command->Invoke(array.Get(),nullptr))) return 12;
    std::wstring marker=std::wstring(argv[2])+L".invoked";
    for(int i=0;i<200 && GetFileAttributesW(marker.c_str())==INVALID_FILE_ATTRIBUTES;i++) Sleep(50);
    if(GetFileAttributesW(marker.c_str())==INVALID_FILE_ATTRIBUTES) return 13;
    puts("PASS: PDF Invoke and path with spaces, Unicode and punctuation");
    puts("PASS: native COM class, title, CLSID, empty selection, non-PDF rejection");
    return 0;
}
