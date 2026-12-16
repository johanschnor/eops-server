page 50114 "EOPS Grid Tariff Periods"
{
    Caption = 'Own Grid Tariff';
    PageType = ListPart;
    SourceTable = "EOPS Grid Tariff Period";
    ApplicationArea = All;
    AutoSplitKey = false;

    layout
    {
        area(Content)
        {
            repeater(Periods)
            {
                field("From Hour"; Rec."From Hour") { ToolTip = 'The first hour of the period, in local time.'; }
                field("To Hour"; Rec."To Hour") { ToolTip = 'The hour the period ends (24 = midnight). A period from 22 to 6 runs over midnight.'; }
                field("Surcharge per kWh"; Rec."Surcharge per kWh") { ToolTip = 'What the grid company adds per kWh in this period, on top of the base price, without VAT. A discount is negative.'; }
                field("Weekdays Only"; Rec."Weekdays Only") { ToolTip = 'The surcharge applies Monday to Friday only.'; }
                field("From Month"; Rec."From Month") { ToolTip = 'The first month (1-12) the period applies. 0 = all year.'; }
                field("To Month"; Rec."To Month") { ToolTip = 'The last month (1-12) the period applies. From 10 to 3 runs over the new year. 0 = all year.'; }
            }
        }
    }
}
