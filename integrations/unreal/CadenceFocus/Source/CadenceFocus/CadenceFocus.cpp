#include "CadenceFocusReply.h"
#include "Containers/Ticker.h"
#include "Framework/Application/SlateApplication.h"
#include "IWebBrowserWindow.h"
#include "Modules/ModuleManager.h"
#include "SWebBrowserView.h"
#include "Widgets/SWidget.h"
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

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
    int Listener = -1;
    int Client = -1;
    double Deadline = 0;
    FTSTicker::FDelegateHandle TickHandle;
    TWeakPtr<IWebBrowserWindow> Bound;
    TStrongObjectPtr<UCadenceFocusReply> Reply;
    FString Request;

    void Finish()
    {
        if (Client >= 0)
            close(Client);
        Client = -1;
        Request.Reset();
    }

    bool Tick(float)
    {
        if (Client >= 0 && FPlatformTime::Seconds() > Deadline)
            Finish();
        if (Client >= 0)
            return true;

        Client = accept4(Listener, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
        if (Client < 0)
            return true;
        struct ucred Peer{};
        socklen_t Size = sizeof(Peer);
        if (getsockopt(Client, SOL_SOCKET, SO_PEERCRED, &Peer, &Size) || Peer.uid != geteuid())
        {
            Finish();
            return true;
        }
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
        Reply.Reset(NewObject<UCadenceFocusReply>());
        Reply->OnReport = [this](const FString& Id, const FString& Token)
        {
            if (Client < 0 || Id != Request)
                return;
            FGuid Value;
            if (FPlatformTime::Seconds() <= Deadline && Bound.IsValid() && Bound.Pin() == FocusedAssistant()
                && FGuid::ParseExact(Token, EGuidFormats::Digits, Value) && Value.IsValid())
                send(Client, TCHAR_TO_UTF8(*Value.ToString(EGuidFormats::Digits)), 32, MSG_NOSIGNAL);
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
        if (Listener >= 0)
            close(Listener);
    }
};

IMPLEMENT_MODULE(FCadenceFocusModule, CadenceFocus)
