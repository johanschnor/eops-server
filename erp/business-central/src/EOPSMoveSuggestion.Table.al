// One production order in a suggestion: a move has one row, a swap two rows with the same Suggestion No. and Fetched At,
// accepted or rejected together. A split has two rows too: the order that is shortened, and a new order for the rest
// ("New Order", with the original's number until it is created). "Quantity Share" is each part's share of the quantity. Accepted and rejected suggestions are kept, so a rejected move is not
// suggested again and there is a record of who accepted what.
table 50101 "EOPS Move Suggestion"
{
    Caption = 'Move Suggestions';
    DataClassification = CustomerContent;
    LookupPageId = "EOPS Move Suggestions";
    DrillDownPageId = "EOPS Move Suggestions";

    fields
    {
        field(1; "Entry No."; Integer)
        {
            Caption = 'Entry No.';
            AutoIncrement = true;
        }
        field(2; "Suggestion No."; Integer) { Caption = 'No.'; }
        field(3; "Fetched At"; DateTime) { Caption = 'Fetched At'; }
        field(4; Kind; Text[10]) { Caption = 'Kind'; }
        field(5; "Quantity Share"; Decimal)
        {
            Caption = 'Quantity Share';
            DecimalPlaces = 0 : 3;
        }
        field(6; "New Order"; Boolean) { Caption = 'New Order'; }
        field(10; "Prod. Order Status"; Enum "Production Order Status") { Caption = 'Order Status'; }
        field(11; "Prod. Order No."; Code[20])
        {
            Caption = 'Production Order';
            TableRelation = "Production Order"."No." where(Status = field("Prod. Order Status"));
        }
        field(12; "Item No."; Code[20]) { Caption = 'Item No.'; }
        field(13; "Item Description"; Text[100]) { Caption = 'Item'; }
        field(14; "Work Center No."; Code[20]) { Caption = 'Work Center'; }
        field(20; "From Text"; Text[80]) { Caption = 'From'; }
        field(21; "To Text"; Text[80]) { Caption = 'To'; }
        field(22; "Original Starting Date-Time"; DateTime) { Caption = 'Original Start'; }
        field(23; "New Starting Date-Time"; DateTime) { Caption = 'New Start'; }
        field(24; "New Ending Date-Time"; DateTime) { Caption = 'New End'; }
        field(30; "Saving (kr.)"; Decimal)
        {
            Caption = 'Saves (LCY)';
            DecimalPlaces = 0 : 0;
        }
        field(31; "CO2 Saving (kg)"; Decimal)
        {
            Caption = 'Saves CO2 (kg)';
            DecimalPlaces = 0 : 0;
        }
        field(32; Reason; Text[250]) { Caption = 'Reason'; }
        field(33; "Valid Alone"; Boolean) { Caption = 'Valid Alone'; }
        field(40; Status; Enum "EOPS Suggestion Status") { Caption = 'Status'; }
        field(41; "Handled By"; Code[50]) { Caption = 'Handled By'; }
        field(42; "Handled At"; DateTime) { Caption = 'Handled At'; }
        field(43; Result; Text[250]) { Caption = 'Result'; }
    }

    keys
    {
        key(PK; "Entry No.") { Clustered = true; }
        key(Order; "Prod. Order No.", "New Starting Date-Time") { }
        key(Open; Status, "Suggestion No.") { }
    }
}
