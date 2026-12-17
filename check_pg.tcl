# Power-grid sign-off on the final layout. openroad accepts no arguments after
# the script, so the ODB path comes from the ODB environment variable:
#   ODB=runs/wokwi/final/odb/tt_um_protocol_emulator.odb openroad -exit check_pg.tcl
if {![info exists ::env(ODB)]} { puts "set ODB to the .odb file"; exit 1 }
read_db $::env(ODB)
foreach n {VPWR VGND} {
  puts "=== $n ==="
  if {[catch {check_power_grid -net $n -error_file pg_$n.rpt} e]} { puts "FAILED: $e" } else { puts "OK" }
}
