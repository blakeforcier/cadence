using UnrealBuildTool;

public class CadenceFocus : ModuleRules
{
    public CadenceFocus(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.NoPCHs;
        PrivateDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Slate", "SlateCore", "WebBrowser" });
    }
}
