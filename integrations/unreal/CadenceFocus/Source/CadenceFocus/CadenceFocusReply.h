#pragma once

#include "CoreMinimal.h"
#include "UObject/Object.h"
#include "CadenceFocusReply.generated.h"

// Only accepts replies to a pending focus check. No access to the clipboard or editor commands.
UCLASS()
class UCadenceFocusReply : public UObject
{
    GENERATED_BODY()
public:
    UFUNCTION()
    void Report(const FString& Request, const FString& Token);

    TFunction<void(const FString&, const FString&)> OnReport;
};
