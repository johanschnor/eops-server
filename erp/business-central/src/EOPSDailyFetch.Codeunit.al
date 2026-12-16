// Fetches move suggestions on the job queue, so they are ready when the planner opens BC. Scheduled from the EOPS Setup
// page ("Fetch Daily" and "Fetch At"), on weekdays, once the next day's electricity prices are out (Energinet publishes
// them around 13:00, so 13:45 is the default).
codeunit 50101 "EOPS Daily Fetch"
{
    TableNo = "Job Queue Entry";

    trigger OnRun()
    var
        PlanningClient: Codeunit "EOPS Planning Client";
    begin
        PlanningClient.FetchSuggestions();
    end;

    /// <summary>Creates, moves or removes the recurring job queue entry from the setup.</summary>
    procedure Schedule(Setup: Record "EOPS Planning Setup")
    var
        JobQueueEntry: Record "Job Queue Entry";
    begin
        JobQueueEntry.SetRange("Object Type to Run", JobQueueEntry."Object Type to Run"::Codeunit);
        JobQueueEntry.SetRange("Object ID to Run", Codeunit::"EOPS Daily Fetch");
        if not JobQueueEntry.IsEmpty() then
            JobQueueEntry.DeleteAll(true);
        if not Setup."Fetch Daily" then
            exit;
        JobQueueEntry.Init();
        JobQueueEntry."Object Type to Run" := JobQueueEntry."Object Type to Run"::Codeunit;
        JobQueueEntry."Object ID to Run" := Codeunit::"EOPS Daily Fetch";
        JobQueueEntry.Description := CopyStr(DescriptionTxt, 1, MaxStrLen(JobQueueEntry.Description));
        JobQueueEntry."Recurring Job" := true;
        JobQueueEntry."Run on Mondays" := true;
        JobQueueEntry."Run on Tuesdays" := true;
        JobQueueEntry."Run on Wednesdays" := true;
        JobQueueEntry."Run on Thursdays" := true;
        JobQueueEntry."Run on Fridays" := true;
        JobQueueEntry."Starting Time" := Setup."Fetch At";
        JobQueueEntry."Earliest Start Date/Time" := NextRun(Setup."Fetch At");
        JobQueueEntry."Maximum No. of Attempts to Run" := 3;
        JobQueueEntry."Rerun Delay (sec.)" := 600;
        Codeunit.Run(Codeunit::"Job Queue - Enqueue", JobQueueEntry);
    end;

    local procedure NextRun(At: Time): DateTime
    begin
        if Time() < At then
            exit(CreateDateTime(Today(), At));
        exit(CreateDateTime(CalcDate('<1D>', Today()), At));
    end;

    var
        DescriptionTxt: Label 'EOPS: get move suggestions';
}
