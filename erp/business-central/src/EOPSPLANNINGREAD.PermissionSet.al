// Compiled against Business Central 29 symbols. Read access to what the planning reads. Assign it to the Entra ID app in Business Central.
permissionset 50100 "EOPS PLANNING READ"
{
    Assignable = true;
    Caption = 'EOPS planning (read)';
    Permissions =
        page "EOPS Item Planning API" = X,
        page "EOPS Production BOM Lines API" = X,
        page "EOPS Routing Lines API" = X,
        page "EOPS Work Centers API" = X,
        page "EOPS Production Orders API" = X,
        page "EOPS Prod. Order Routing API" = X,
        tabledata Item = R,
        tabledata "Production BOM Line" = R,
        tabledata "Routing Line" = R,
        tabledata "Work Center" = R,
        tabledata "Production Order" = R,
        tabledata "Prod. Order Routing Line" = R;
}
