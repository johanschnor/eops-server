// The planner's list each morning: concrete moves of their own production orders, each with what it saves.
page 50111 "EOPS Move Suggestions"
{
    Caption = 'Move Suggestions';
    PageType = List;
    SourceTable = "EOPS Move Suggestion";
    SourceTableView = sorting(Status, "Suggestion No.") where(Status = const(Open));
    UsageCategory = Tasks;
    ApplicationArea = All;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;
    Editable = false;

    layout
    {
        area(Content)
        {
            repeater(Lines)
            {
                field("Suggestion No."; Rec."Suggestion No.") { ToolTip = 'The suggestion''s number. No. 2 is calculated with no. 1 taken.'; }
                field(Kind; Rec.Kind) { ToolTip = 'move: one order is moved. swap: two orders on the same work center change places. split: the order is shortened and a new order makes the rest. The rows of a suggestion are accepted or rejected together.'; }
                field("Quantity Share"; Rec."Quantity Share") { ToolTip = 'For a split: the share of the order''s quantity this row makes.'; }
                field("New Order"; Rec."New Order") { ToolTip = 'For a split: this row becomes a new production order when the suggestion is accepted.'; }
                field("Prod. Order No."; Rec."Prod. Order No.") { ToolTip = 'The production order that is moved.'; }
                field("Item Description"; Rec."Item Description") { ToolTip = 'The item.'; }
                field("Work Center No."; Rec."Work Center No.") { ToolTip = 'The work center. The order stays on it.'; }
                field("From Text"; Rec."From Text") { ToolTip = 'When the order runs today.'; }
                field("To Text"; Rec."To Text") { ToolTip = 'When it should run instead.'; }
                field("Saving (kr.)"; Rec."Saving (kr.)") { ToolTip = 'What the move saves in power, wages and stock.'; }
                field("CO2 Saving (kg)"; Rec."CO2 Saving (kg)") { ToolTip = 'What the move saves in CO2 from the power.'; }
                field("Valid Alone"; Rec."Valid Alone") { ToolTip = 'Whether the move also holds if it is taken alone.'; }
                field(Reason; Rec.Reason) { ToolTip = 'The price and CO2 of the power before and after.'; }
                field("Prod. Order Status"; Rec."Prod. Order Status") { ToolTip = 'Released orders are not changed automatically.'; }
                field(Status; Rec.Status) { ToolTip = 'Open, accepted or rejected.'; }
            }
        }
    }

    actions
    {
        area(Processing)
        {
            action(Fetch)
            {
                Caption = 'Get Suggestions';
                Image = Refresh;
                ToolTip = 'Sends production orders, items and routings to EOPS and gets new suggestions. Deliveries, stock and crew hold in every suggestion.';

                trigger OnAction()
                var
                    Count: Integer;
                begin
                    Count := PlanningClient.FetchSuggestions();
                    Message(FetchedMsg, Count);
                    CurrPage.Update(false);
                end;
            }
            action(AcceptAction)
            {
                Caption = 'Accept';
                Image = Approve;
                ToolTip = 'Moves the production order (for a swap, both orders) to the new start and refreshes it forward.';

                trigger OnAction()
                begin
                    if not Confirm(AcceptQst, false, Rec."Prod. Order No.", Rec."To Text", Rec."Saving (kr.)", Rec."CO2 Saving (kg)") then
                        exit;
                    PlanningClient.Accept(Rec);
                    Message(AcceptedMsg, Rec.Result);
                    CurrPage.Update(false);
                end;
            }
            action(RejectAction)
            {
                Caption = 'Reject';
                Image = Reject;
                ToolTip = 'Rejects the suggestion (for a swap, both rows). The same move is not suggested again.';

                trigger OnAction()
                begin
                    PlanningClient.Reject(Rec);
                    CurrPage.Update(false);
                end;
            }
        }
        area(Navigation)
        {
            action(History)
            {
                Caption = 'Handled Suggestions';
                Image = History;
                RunObject = page "EOPS Move Suggestion History";
                ToolTip = 'Accepted and rejected suggestions, and who handled them.';
            }
            action(SetupAction)
            {
                Caption = 'Setup';
                Image = Setup;
                RunObject = page "EOPS Planning Setup";
                ToolTip = 'Service address, API key and the factory''s shifts and price agreement.';
            }
        }
        area(Promoted)
        {
            actionref(Fetch_Promoted; Fetch) { }
            actionref(Accept_Promoted; AcceptAction) { }
            actionref(Reject_Promoted; RejectAction) { }
        }
    }

    var
        PlanningClient: Codeunit "EOPS Planning Client";
        FetchedMsg: Label '%1 suggestions fetched.', Comment = '%1 = count';
        AcceptQst: Label 'Move production order %1 to %2? It saves %3 (LCY) and %4 kg CO2. The order is refreshed forward from the new start.', Comment = '%1 = order, %2 = new time, %3 = amount in local currency, %4 = kg';
        AcceptedMsg: Label '%1', Locked = true;
}
