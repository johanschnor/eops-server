// The energy of one item on one machine: a routing line is an operation of an item's routing on one work center, so its
// kWh per unit is exactly "this product on this machine". Empty (0) means unknown: EOPS then estimates it from the
// meter or from the work center's running kW and the run time.
tableextension 50101 "EOPS Routing Line" extends "Routing Line"
{
    fields
    {
        field(50100; "EOPS kWh per Unit"; Decimal)
        {
            Caption = 'kWh per Unit';
            DataClassification = CustomerContent;
            DecimalPlaces = 0 : 5;
            MinValue = 0;
        }
        field(50101; "EOPS Setup kWh"; Decimal)
        {
            Caption = 'Setup kWh';
            DataClassification = CustomerContent;
            DecimalPlaces = 0 : 2;
            MinValue = 0;
        }
    }
}
