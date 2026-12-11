/*
 * BC-250 processor idle states, as the hardware really has them.
 *
 * The firmware's own table ("BC25" / "CSTCOM3") lists three states: C1 (MWAIT),
 * C2 (I/O port 0x414) and C3 (I/O port 0x415). On this processor both ports
 * are programmed identically (MSR C001_0296 = 0x484848), so "C3" is the same
 * core-C6 state as C2 under a second name. This table lists C1 and C2 only.
 *
 * Every processor's _CST calls \PCST, so replacing this one table is enough.
 */
DefinitionBlock ("", "SSDT", 2, "BC25", "CSTCOM2", 0x00000001)
{
    Method (PCST, 0, NotSerialized)
    {
        Return (Package (0x03)
        {
            0x02,
            Package (0x04)
            {
                ResourceTemplate ()
                {
                    Register (FFixedHW, 0x02, 0x02, 0x0000000000000000, ,)
                },
                One,
                One,
                Zero
            },
            Package (0x04)
            {
                ResourceTemplate ()
                {
                    Register (SystemIO, 0x08, 0x00, 0x0000000000000414, 0x01, )
                },
                0x02,
                0x015E,
                Zero
            }
        })
    }
}
