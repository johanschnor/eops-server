page 50112 "EOPS Move Suggestion History"
{
    Caption = 'Handled Move Suggestions';
    PageType = List;
    SourceTable = "EOPS Move Suggestion";
    SourceTableView = sorting("Entry No.") order(descending) where(Status = filter(Accepted | Rejected));
    ApplicationArea = All;
    Editable = false;

    layout
    {
        area(Content)
        {
            repeater(Lines)
            {
                field("Handled At"; Rec."Handled At") { ToolTip = 'When the suggestion was handled.'; }
                field("Handled By"; Rec."Handled By") { ToolTip = 'Who handled it.'; }
                field(Status; Rec.Status) { ToolTip = 'Accepted or rejected.'; }
                field("Prod. Order No."; Rec."Prod. Order No.") { ToolTip = 'The production order.'; }
                field("Item Description"; Rec."Item Description") { ToolTip = 'The item.'; }
                field("From Text"; Rec."From Text") { ToolTip = 'When the order ran before.'; }
                field("To Text"; Rec."To Text") { ToolTip = 'The suggested time.'; }
                field("Saving (kr.)"; Rec."Saving (kr.)") { ToolTip = 'What the move was expected to save.'; }
                field("CO2 Saving (kg)"; Rec."CO2 Saving (kg)") { ToolTip = 'CO2 the move was expected to save.'; }
                field(Result; Rec.Result) { ToolTip = 'The order''s new start and end after it was refreshed.'; }
            }
        }
    }
}
