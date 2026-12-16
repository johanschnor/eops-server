// The EOPS box on the planner's role center: today's suggestions and what they save, what was accepted the last 30
// days, and the two actions the planner needs from there.
page 50113 "EOPS Activities"
{
    Caption = 'EOPS';
    PageType = CardPart;
    SourceTable = "EOPS Cue";
    RefreshOnActivate = true;
    ShowFilter = false;

    layout
    {
        area(Content)
        {
            cuegroup(Today)
            {
                Caption = 'Move Suggestions';

                field("Open Suggestions"; Rec."Open Suggestions")
                {
                    ApplicationArea = All;
                    DrillDownPageId = "EOPS Move Suggestions";
                    ToolTip = 'Open suggestions to move, swap or split production orders.';
                }
                field("Open Saving"; Rec."Open Saving")
                {
                    ApplicationArea = All;
                    ToolTip = 'What the open suggestions save together in power, wages and stock.';

                    trigger OnDrillDown()
                    begin
                        Page.Run(Page::"EOPS Move Suggestions");
                    end;
                }
                field("Open CO2"; Rec."Open CO2")
                {
                    ApplicationArea = All;
                    ToolTip = 'What the open suggestions save in CO2 from the power.';

                    trigger OnDrillDown()
                    begin
                        Page.Run(Page::"EOPS Move Suggestions");
                    end;
                }
            }
            cuegroup(Shortcuts)
            {
                Caption = 'Actions';

                actions
                {
                    action(Fetch)
                    {
                        ApplicationArea = All;
                        Caption = 'Get Suggestions';
                        Image = TileReport;
                        ToolTip = 'Sends the production orders to EOPS and gets new suggestions.';

                        trigger OnAction()
                        var
                            PlanningClient: Codeunit "EOPS Planning Client";
                        begin
                            PlanningClient.FetchSuggestions();
                            CurrPage.Update(false);
                            Page.Run(Page::"EOPS Move Suggestions");
                        end;
                    }
                    action(Setup)
                    {
                        ApplicationArea = All;
                        Caption = 'Setup';
                        Image = TileSettings;
                        RunObject = page "EOPS Planning Setup";
                        ToolTip = 'Service address, API key, shifts and price agreement.';
                    }
                }
            }
            cuegroup(Done)
            {
                Caption = 'Accepted, Last 30 Days';

                field("Accepted Saving"; Rec."Accepted Saving")
                {
                    ApplicationArea = All;
                    ToolTip = 'What the accepted suggestions were expected to save in the last 30 days.';

                    trigger OnDrillDown()
                    begin
                        Page.Run(Page::"EOPS Move Suggestion History");
                    end;
                }
                field("Accepted CO2"; Rec."Accepted CO2")
                {
                    ApplicationArea = All;
                    ToolTip = 'CO2 the accepted suggestions were expected to save in the last 30 days.';

                    trigger OnDrillDown()
                    begin
                        Page.Run(Page::"EOPS Move Suggestion History");
                    end;
                }
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.Reset();
        if not Rec.Get() then begin
            Rec.Init();
            Rec.Insert();
        end;
        Rec.SetFilter("Since Filter", '>=%1', CreateDateTime(CalcDate('<-30D>', Today()), 0T));
    end;
}
