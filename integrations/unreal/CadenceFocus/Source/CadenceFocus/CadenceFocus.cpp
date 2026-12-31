#include "CadenceFocusReply.h"
#include "Containers/Ticker.h"
#include "Framework/Application/SlateApplication.h"
#include "IWebBrowserWindow.h"
#include "Modules/ModuleManager.h"
#include "SWebBrowserView.h"
#include "Widgets/SWidget.h"
#if PLATFORM_WINDOWS
#include "Windows/AllowWindowsPlatformTypes.h"
#include <windows.h>
#include <sddl.h>
#include "Windows/HideWindowsPlatformTypes.h"
#elif PLATFORM_LINUX
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#endif

void UCadenceFocusReply::Report(const FString& Request, const FString& Token)
{
    if (OnReport)
        OnReport(Request, Token);
}

namespace
{
// Restrict the probe to the Assistant's own browser, never a level viewport,
// a console, another embedded page, or an Epic login dialog.
TSharedPtr<IWebBrowserWindow> FocusedAssistant()
{
    if (!FSlateApplication::IsInitialized() || !FSlateApplication::Get().IsActive())
        return nullptr;
    TSharedPtr<IWebBrowserWindow> Browser;
    for (auto Widget = FSlateApplication::Get().GetKeyboardFocusedWidget(); Widget;
         Widget = Widget->GetParentWidget())
    {
        if (Widget->GetType() == TEXT("SWebBrowserView"))
            Browser = StaticCastSharedPtr<SWebBrowserView>(Widget)->GetBrowserWindow();
        if (Widget->GetType() == TEXT("SAIAssistantWebBrowser") && Browser &&
            Browser->GetUrl().StartsWith(TEXT("https://dev.epicgames.com/embed-view/assistant/")))
            return Browser;
    }
    return nullptr;
}

// Return a random identity, never DOM content. A new document, editor, edit,
// selection or caret position invalidates the previous identity.
const TCHAR* Probe = TEXT(R"JS(
(() => {
    function check() {
        if (location.origin !== 'https://dev.epicgames.com' ||
            !location.pathname.startsWith('/embed-view/assistant/') || !document.hasFocus()) return '';
        const el = document.activeElement;
        if (!el || !el.getClientRects().length ||
            el.closest('[aria-disabled=true],[aria-readonly=true],[inert],[hidden]')) return '';
        let node, offset;
        if (el instanceof HTMLTextAreaElement) {
            if (el.disabled || el.readOnly || el.selectionStart !== el.selectionEnd) return '';
            node = el;
            offset = el.selectionStart;
        } else if (el.isContentEditable && el !== document.body) {
            const sel = window.getSelection();
            if (!sel || sel.rangeCount !== 1 || !sel.isCollapsed || !el.contains(sel.anchorNode)) return '';
            node = sel.anchorNode;
            offset = sel.anchorOffset;
        } else return '';
        const key = Symbol.for('cadence.focus');
        const prior = el[key];
        if (!prior) {
            const reset = () => { el[key] = {}; };
            el.addEventListener('input', reset);
            el.addEventListener('blur', reset);
        }
        if (!prior || prior.node !== node || prior.offset !== offset)
            el[key] = {node, offset, id: crypto.randomUUID().replaceAll('-', '')};
        return el[key].id;
    }
    window.ue.cadencefocus.report('__REQUEST__', check());
})();
)JS");
}

class FCadenceFocusModule final : public IModuleInterface
{
#if PLATFORM_WINDOWS
    HANDLE PendingPipe = INVALID_HANDLE_VALUE;
    HANDLE ClientPipe = INVALID_HANDLE_VALUE;
    HANDLE ConnectEvent = nullptr;
    OVERLAPPED ConnectOverlapped{};
    bool ConnectPending = false;
    bool ConnectedReady = false;
    PSECURITY_DESCRIPTOR SecurityDescriptor = nullptr;
    FString PipeName;
#elif PLATFORM_LINUX
    int Listener = -1;
    int Client = -1;
#endif
    double Deadline = 0;
    FTSTicker::FDelegateHandle TickHandle;
    TWeakPtr<IWebBrowserWindow> Bound;
    TStrongObjectPtr<UCadenceFocusReply> Reply;
    FString Request;

#if PLATFORM_WINDOWS
    bool InitSecurityDescriptor()
    {
        HANDLE Token = nullptr;
        if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &Token))
            return false;
        DWORD Size = 0;
        GetTokenInformation(Token, TokenUser, nullptr, 0, &Size);
        TArray<uint8> Buffer;
        Buffer.SetNumZeroed(Size);
        bool Ok = Size > 0 && GetTokenInformation(Token, TokenUser, Buffer.GetData(), Size, &Size);
        CloseHandle(Token);
        if (!Ok)
            return false;
        LPWSTR SidText = nullptr;
        const auto* User = reinterpret_cast<const TOKEN_USER*>(Buffer.GetData());
        if (!ConvertSidToStringSidW(User->User.Sid, &SidText) || !SidText)
            return false;
        // Restrict pipe access to the current logged-in Windows user only.
        const FString Sddl = FString::Printf(TEXT("D:(A;;GRGW;;;%s)"), SidText);
        LocalFree(SidText);
        return ConvertStringSecurityDescriptorToSecurityDescriptorW(
            *Sddl, SDDL_REVISION_1, &SecurityDescriptor, nullptr) != 0;
    }

    void StartListener()
    {
        if (PendingPipe != INVALID_HANDLE_VALUE || !SecurityDescriptor || !ConnectEvent)
            return;
        SECURITY_ATTRIBUTES Sa{ sizeof(SECURITY_ATTRIBUTES), SecurityDescriptor, FALSE };
        PendingPipe = CreateNamedPipeW(
            *PipeName,
            PIPE_ACCESS_OUTBOUND | FILE_FLAG_OVERLAPPED,
            PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
            4, 64, 0, 0, &Sa);
        if (PendingPipe == INVALID_HANDLE_VALUE)
            return;
        ResetEvent(ConnectEvent);
        FMemory::Memzero(ConnectOverlapped);
        ConnectOverlapped.hEvent = ConnectEvent;
        ConnectPending = false;
        ConnectedReady = false;
        if (ConnectNamedPipe(PendingPipe, &ConnectOverlapped))
        {
            ConnectedReady = true;
        }
        else
        {
            const DWORD Err = GetLastError();
            if (Err == ERROR_PIPE_CONNECTED)
                ConnectedReady = true;
            else if (Err == ERROR_IO_PENDING)
                ConnectPending = true;
            else
            {
                CloseHandle(PendingPipe);
                PendingPipe = INVALID_HANDLE_VALUE;
            }
        }
    }
#endif

    bool HasClient() const
    {
#if PLATFORM_WINDOWS
        return ClientPipe != INVALID_HANDLE_VALUE;
#elif PLATFORM_LINUX
        return Client >= 0;
#else
        return false;
#endif
    }

    void SendToken(const char* Data, int Length)
    {
#if PLATFORM_WINDOWS
        if (ClientPipe == INVALID_HANDLE_VALUE)
            return;
        OVERLAPPED WriteOv{};
        HANDLE Ev = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        WriteOv.hEvent = Ev;
        DWORD Written = 0;
        if (!WriteFile(ClientPipe, Data, static_cast<DWORD>(Length), &Written, &WriteOv))
        {
            if (GetLastError() == ERROR_IO_PENDING && Ev)
            {
                if (WaitForSingleObject(Ev, 250) == WAIT_OBJECT_0)
                    GetOverlappedResult(ClientPipe, &WriteOv, &Written, FALSE);
                else
                    CancelIoEx(ClientPipe, &WriteOv);
            }
        }
        FlushFileBuffers(ClientPipe);
        if (Ev)
            CloseHandle(Ev);
#elif PLATFORM_LINUX
        if (Client >= 0)
            send(Client, Data, Length, MSG_NOSIGNAL);
#endif
    }

    void Finish()
    {
#if PLATFORM_WINDOWS
        if (ClientPipe != INVALID_HANDLE_VALUE)
        {
            DisconnectNamedPipe(ClientPipe);
            CloseHandle(ClientPipe);
            ClientPipe = INVALID_HANDLE_VALUE;
        }
#elif PLATFORM_LINUX
        if (Client >= 0)
            close(Client);
        Client = -1;
#endif
        Request.Reset();
    }

    bool AcceptClient()
    {
#if PLATFORM_WINDOWS
        if (PendingPipe == INVALID_HANDLE_VALUE)
            StartListener();
        if (PendingPipe == INVALID_HANDLE_VALUE)
            return false;
        if (ConnectPending)
        {
            if (!HasOverlappedIoCompleted(&ConnectOverlapped))
                return false;
            DWORD Transferred = 0;
            ConnectPending = false;
            if (!GetOverlappedResult(PendingPipe, &ConnectOverlapped, &Transferred, FALSE))
            {
                CloseHandle(PendingPipe);
                PendingPipe = INVALID_HANDLE_VALUE;
                StartListener();
                return false;
            }
            ConnectedReady = true;
        }
        if (!ConnectedReady)
            return false;
        ClientPipe = PendingPipe;
        PendingPipe = INVALID_HANDLE_VALUE;
        ConnectedReady = false;
        StartListener();
        return true;
#elif PLATFORM_LINUX
        Client = accept4(Listener, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
        if (Client < 0)
            return false;
        struct ucred Peer{};
        socklen_t Size = sizeof(Peer);
        if (getsockopt(Client, SOL_SOCKET, SO_PEERCRED, &Peer, &Size) || Peer.uid != geteuid())
        {
            Finish();
            return false;
        }
        return true;
#else
        return false;
#endif
    }

    bool Tick(float)
    {
        if (HasClient() && FPlatformTime::Seconds() > Deadline)
            Finish();
        if (HasClient())
            return true;

        if (!AcceptClient())
            return true;
        const auto Browser = FocusedAssistant();
        if (!Browser)
        {
            Finish();
            return true;
        }
        if (Browser != Bound.Pin())
        {
            if (const auto Previous = Bound.Pin())
                Previous->UnbindUObject(TEXT("cadencefocus"), Reply.Get());
            Bound = Browser;
            Browser->BindUObject(TEXT("cadencefocus"), Reply.Get());
        }
        Deadline = FPlatformTime::Seconds() + 0.45;
        Request = FGuid::NewGuid().ToString(EGuidFormats::Digits);
        Browser->ExecuteJavascript(FString(Probe).Replace(TEXT("__REQUEST__"), *Request));
        return true;
    }

public:
    void StartupModule() override
    {
        if (IsRunningCommandlet())
            return;
#if PLATFORM_WINDOWS
        // A local same-user Windows named pipe. Connecting is the only request.
        // No commands, filenames or JavaScript are accepted from clients.
        if (!InitSecurityDescriptor())
            return;
        ConnectEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!ConnectEvent)
            return;
        PipeName = FString::Printf(TEXT("\\\\.\\pipe\\cadence-assistant-%u"), GetCurrentProcessId());
        StartListener();
        if (PendingPipe == INVALID_HANDLE_VALUE)
            return;
#elif PLATFORM_LINUX
        // A local Linux abstract socket. Connecting is the only request.
        // No commands, filenames or JavaScript are accepted from clients.
        sockaddr_un Address{};
        Address.sun_family = AF_UNIX;
        const int Length = snprintf(Address.sun_path + 1, sizeof(Address.sun_path) - 1,
            "cadence-assistant-%d", getpid());
        Listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (Listener < 0 || bind(Listener, reinterpret_cast<sockaddr*>(&Address),
                offsetof(sockaddr_un, sun_path) + 1 + Length) || listen(Listener, 4))
            return;
#else
        return;
#endif
        Reply.Reset(NewObject<UCadenceFocusReply>());
        Reply->OnReport = [this](const FString& Id, const FString& Token)
        {
            if (!HasClient() || Id != Request)
                return;
            FGuid Value;
            if (FPlatformTime::Seconds() <= Deadline && Bound.IsValid() && Bound.Pin() == FocusedAssistant()
                && FGuid::ParseExact(Token, EGuidFormats::Digits, Value) && Value.IsValid())
                SendToken(TCHAR_TO_UTF8(*Value.ToString(EGuidFormats::Digits)), 32);
            Finish();
        };
        TickHandle = FTSTicker::GetCoreTicker().AddTicker(
            FTickerDelegate::CreateRaw(this, &FCadenceFocusModule::Tick));
    }

    void ShutdownModule() override
    {
        FTSTicker::GetCoreTicker().RemoveTicker(TickHandle);
        if (Reply.IsValid())
        {
            Reply->OnReport = nullptr;
            if (const auto Browser = Bound.Pin())
                Browser->UnbindUObject(TEXT("cadencefocus"), Reply.Get());
            Reply.Reset();
        }
        Finish();
#if PLATFORM_WINDOWS
        if (PendingPipe != INVALID_HANDLE_VALUE)
        {
            if (ConnectPending)
                CancelIoEx(PendingPipe, &ConnectOverlapped);
            CloseHandle(PendingPipe);
            PendingPipe = INVALID_HANDLE_VALUE;
        }
        if (ConnectEvent)
        {
            CloseHandle(ConnectEvent);
            ConnectEvent = nullptr;
        }
        if (SecurityDescriptor)
        {
            LocalFree(SecurityDescriptor);
            SecurityDescriptor = nullptr;
        }
#elif PLATFORM_LINUX
        if (Listener >= 0)
            close(Listener);
#endif
    }
};

IMPLEMENT_MODULE(FCadenceFocusModule, CadenceFocus)
