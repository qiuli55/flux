package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UnsavedChangesGuardTest {

    private val route = "create/doc/3f2504e0-4f89-41d3-9a0c-0305e82c3301/edit"

    @Test
    fun cleanPageLeavesImmediately() {
        val guard = UnsavedChangesGuard()
        var left = 0
        guard.register(route) { false }

        assertEquals(LeaveDecision.LEAVE_NOW, guard.requestLeave(route) { left++ })
        assertEquals(1, left)
        assertEquals(UnsavedChangesState.Idle, guard.state)
    }

    @Test
    fun unregisteredPageLeavesImmediately() {
        val guard = UnsavedChangesGuard()
        var left = 0
        assertEquals(LeaveDecision.LEAVE_NOW, guard.requestLeave("chat/home") { left++ })
        assertEquals(1, left)
    }

    @Test
    fun dirtyPageWaitsForConfirmation() {
        val guard = UnsavedChangesGuard()
        var left = 0
        guard.register(route) { true }

        assertEquals(
            LeaveDecision.SHOW_CONFIRMATION,
            guard.requestLeave(route) { left++ },
        )
        assertEquals(0, left)
        assertEquals(UnsavedChangesState.AwaitingConfirmation, guard.state)
    }

    @Test
    fun discardRunsPendingActionExactlyOnce() {
        val guard = UnsavedChangesGuard()
        var left = 0
        guard.register(route) { true }
        guard.requestLeave(route) { left++ }

        assertTrue(guard.confirmDiscard())
        assertEquals(1, left)
        assertEquals(UnsavedChangesState.Idle, guard.state)

        // 再次确认不应重复执行。
        assertFalse(guard.confirmDiscard())
        assertEquals(1, left)
    }

    @Test
    fun keepEditingDropsPendingAction() {
        val guard = UnsavedChangesGuard()
        var left = 0
        guard.register(route) { true }
        guard.requestLeave(route) { left++ }

        guard.keepEditing()
        assertEquals(UnsavedChangesState.Idle, guard.state)
        assertFalse(guard.confirmDiscard())
        assertEquals(0, left)
    }

    @Test
    fun repeatedBackPressDoesNotReplacePendingAction() {
        val guard = UnsavedChangesGuard()
        var first = 0
        var second = 0
        guard.register(route) { true }
        guard.requestLeave(route) { first++ }

        assertEquals(
            LeaveDecision.SHOW_CONFIRMATION,
            guard.requestLeave(route) { second++ },
        )
        assertTrue(guard.confirmDiscard())
        assertEquals(1, first)
        assertEquals(0, second)
    }

    @Test
    fun sourceFailureIsTreatedAsDirty() {
        val guard = UnsavedChangesGuard()
        guard.register(route) { error("state broken") }
        assertEquals(
            LeaveDecision.SHOW_CONFIRMATION,
            guard.requestLeave(route) { },
        )
    }

    @Test
    fun unregisterStopsChecking() {
        val guard = UnsavedChangesGuard()
        val unregister = guard.register(route) { true }
        unregister()
        var left = 0
        assertEquals(LeaveDecision.LEAVE_NOW, guard.requestLeave(route) { left++ })
        assertEquals(1, left)
    }
}
